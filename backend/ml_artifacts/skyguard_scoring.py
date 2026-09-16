"""SkyGuard scoring — imported by the FastAPI detection engine AND by the training
notebook's evaluation, so train/serve behaviour cannot drift apart.

Every component score is a piecewise-linear map of a raw residual through
quantiles measured on clean held-out data (the `knots`), so a severity band
corresponds to a stated false-alarm rate rather than an arbitrary sigma count.
"""
import numpy as np

THRESHOLDS = [0.40, 0.70, 0.85]
BANDS = [(0.85, "Critical"), (0.70, "High"), (0.40, "Suspicious"), (0.0, "Normal")]
W_CLUSTERED = {"t": 0.40, "s": 0.30, "c": 0.30}
W_ISOLATED = {"t": 0.50, "s": 0.15, "c": 0.35}
KNOT_SCORES = [0.00, 0.40, 0.70, 1.00]


def clamp(v):
    return float(min(max(v, 0.0), 1.0))


def score_from_knots(resid, knots, headroom=False):
    """Raw residual -> 0-1. `knots` are |resid| at the 50/95/99/99.5th percentile
    of clean data, so 0.40 == a 5% false-alarm rate on this component alone.

    `headroom=True` extends the top segment linearly instead of clamping at 1.00.
    A PUBLISHED score must clamp: it is a probability statement, and 1.00 means
    "at or beyond the 99.5th percentile of clean data" -- there is nothing more
    to say. But the station-level statistic is a maximum over twelve such scores,
    and a maximum of clamped values is itself clamped. Measured on clean data,
    the 99th and 99.5th percentile of the station statistic were BOTH exactly
    1.00, which collapses its calibration curve onto a single point and makes the
    Critical band unreachable -- every injected fault topped out at 0.70. So the
    internal statistic keeps its ordering into the tail and only the final,
    published number is clamped.
    """
    x = abs(float(resid))
    if headroom and len(knots) >= 2 and x > knots[-1]:
        span = knots[-1] - knots[-2]
        slope = (KNOT_SCORES[-1] - KNOT_SCORES[-2]) / span if span > 1e-12 else 0.0
        return float(KNOT_SCORES[-1] + (x - knots[-1]) * slope)
    return clamp(np.interp(x, knots, KNOT_SCORES))


def temporal_score(x, rolling_mean, rolling_std, knots, headroom=False):
    """Spec formula |x - mean| / std, then calibrated."""
    if rolling_std is None or not np.isfinite(rolling_std) or rolling_std < 1e-6:
        return 0.0
    return score_from_knots((x - rolling_mean) / rolling_std, knots, headroom)


def spatial_score(station_dev, neighbour_devs, knots, isolated=False, headroom=False):
    """Own deviation-from-climatology vs the MEAN deviation of cluster neighbours.
    Weights sum to 1 by construction, so a coherent regional move cancels out and
    scores near zero -- that is what separates 'atmosphere' from 'sensor'."""
    if isolated or not neighbour_devs:
        return 0.5
    return score_from_knots(station_dev - float(np.mean(neighbour_devs)), knots, headroom)


def cross_sensor_score(observed, preds, knots_by_param):
    """Worst physical inconsistency across the station's own sensors."""
    if not preds:
        return 0.0
    return max(score_from_knots(observed[p] - preds[p], knots_by_param[p]) for p in preds)


def fuse(t, s, c, isolated=False, clamp_result=True):
    w = W_ISOLATED if isolated else W_CLUSTERED
    v = w["t"] * t + w["s"] * s + w["c"] * c
    return clamp(v) if clamp_result else float(v)


def severity(final):
    for cut, name in BANDS:
        if final >= cut:
            return name
    return "Normal"


def confidence(final):
    """Distance from the nearest band boundary -- a score sitting on a threshold is
    inherently low-confidence."""
    nearest = min(THRESHOLDS, key=lambda t: abs(final - t))
    return float(min(99, 50 + abs(final - nearest) * 100))


def is_flatline(primary, others, eps=1e-9, min_len=4):
    """RCA rule 4: this sensor has not moved at all while its companions have.

    A stuck sensor is invisible to the temporal channel by construction -- a
    constant series has zero variance, so |x - rolling_mean| / rolling_std sits
    at ~0 however wrong the frozen value is. Measured on real ERA5 data, the
    score-based rules alone caught only 62% of injected stuck faults. It has to
    be caught structurally, on the raw readings, which is why DESIGN_NOTES.md lists
    rule 4 apart from the three score-based rules.

    primary : the last `min_len` raw readings of the parameter under test. Only
              the tail is inspected, so a longer surrounding window can be
              passed without hiding a fresh freeze.
    others  : {param: readings} for the station's other sensors over the same
              window. At least one must be moving -- otherwise a genuinely calm
              hour, where nothing changes, would read as a fault.

    `min_len` is per-parameter and NOT cosmetic. Archived humidity is quantised
    to whole percent, so it sits at exactly one value for five straight hours in
    0.27% of real windows -- with eight stations that is a false STUCK verdict
    every few minutes of replay, and two were observed in a 120-tick clean run.
    The measured natural rate of an exactly-flat run, by length:

        readings      4        5        6        7        8
        temp      0.077%   0.013%   0.002%   0.002%   0.000%
        humidity  0.774%   0.272%   0.107%   0.034%   0.006%
        pressure  0.026%   0.000%   0.000%   0.000%   0.000%
        wind      0.006%   0.000%   0.000%   0.000%   0.000%

    Requiring companions to move by some fraction of their own spread was tried
    instead and rejected: it removes only 43% of the natural humidity flatlines
    while also rejecting genuine freezes that happen during a calm hour. Run
    length is the honest discriminator -- at whole-percent resolution a freeze
    simply is not distinguishable from calm weather any sooner.
    """
    p = np.asarray(primary, dtype=float)
    p = p[np.isfinite(p)]
    if p.size < min_len:
        return False
    p = p[-min_len:]                       # judge the freshest run only
    if float(np.ptp(p)) > eps:
        return False
    for vals in others.values():
        v = np.asarray(vals, dtype=float)
        v = v[np.isfinite(v)]
        if v.size >= 2 and float(np.ptp(v)) > eps:
            return True
    return False


def classify(t, s, c, final, isolated=False, flatline=False, magnitude=None):
    """RCA rules 1-4 from DESIGN_NOTES.md. Rules 5-6 (comm-failure, corruption) stay in
    the ingestion layer -- they are answered by "did a reading arrive" and "is it
    inside the physical range", neither of which needs a score.

    `flatline` comes from is_flatline() on the raw window and short-circuits
    everything: a frozen sensor produces a near-zero fused score, so it would
    otherwise be filed as NORMAL.

    Two deliberate departures from a literal reading of the spec, both forced by
    arithmetic -- see the notebook's section 10 for the measurements:

    1. Band gating uses `max(final, t)`, not `final`. A genuine regional event has
       spatial ~= 0 and cross-sensor ~= 0 by definition, so with weights
       0.4/0.3/0.3 its `final` caps out at 0.40 and can never reach High. RCA
       rule 2 would then be unreachable. The event's magnitude lives in the
       temporal channel, so that is what gates the band.
    2. Isolated stations (no cluster neighbours) score a fixed spatial 0.5, which
       satisfies neither `s > 0.6` nor `s < 0.4`. Every verdict would be
       UNCERTAIN. With no spatial evidence available, cross-sensor consistency
       becomes the sole discriminator.

    `magnitude` lets the caller supply the band-gating number directly. The
    engine scores a station by taking the worst of four parameters, which needs
    its own calibration before it means anything (see backend/app/calibration.py),
    and the verdict has to be gated on exactly the number the severity badge and
    the map colour are read from -- otherwise a row shows "Normal" beside a
    verdict of "POSSIBLE STUCK SENSOR". When omitted the local max(final, t) is
    used, so the notebook's own evaluation is unaffected.
    """
    if flatline:
        return "POSSIBLE STUCK SENSOR"
    magnitude = max(final, t) if magnitude is None else magnitude
    if magnitude < 0.40:
        return "NORMAL"
    if isolated:
        # Band gate FIRST, exactly as for a clustered station. Testing the
        # cross-sensor channel ahead of it let an isolated station be declared
        # SENSOR MALFUNCTION while still in the Suspicious band, which rule 1
        # reserves for High/Critical. It was not a rare corner: on a clean
        # replay month 53 of the 70 false sensor-fault verdicts were exactly
        # this -- an isolated station at magnitude 0.40-0.69 -- against zero
        # from clustered stations, because clustered stations were gated and
        # isolated ones were not. Typical row: temporal 0.26, cross 1.00,
        # magnitude 0.43 -- the station's own history says nothing is wrong,
        # and "monitor" is the honest answer rather than "dispatch an engineer".
        if magnitude < 0.70:
            return "SUSPICIOUS - MONITOR"
        if c > 0.60:
            return "SENSOR MALFUNCTION"
        return ("POTENTIAL GENUINE METEOROLOGICAL EVENT" if c < 0.35
                else "UNCERTAIN - OPERATOR REVIEW")
    if magnitude < 0.70:
        return "SUSPICIOUS - MONITOR"
    if s > 0.6 and c > 0.5:
        return "SENSOR MALFUNCTION"
    if s < 0.4 and c < 0.4:
        return "POTENTIAL GENUINE METEOROLOGICAL EVENT"
    return "UNCERTAIN - OPERATOR REVIEW"


def is_uncertain(t, s, c, isolated=False):
    """DESIGN_NOTES.md's uncertain-state check: the signals match NEITHER known pattern.

    Note this is deliberately not a spread test. Wide spread between the three
    scores is the *signature* of both canonical patterns -- a genuine regional
    event is high-temporal/low-spatial, a sensor fault is low-temporal/high-
    spatial -- so a spread test rejects precisely the two cases it should be
    classifying. Uncertainty is the fallback after both patterns fail to match.
    """
    return classify(t, s, c, fuse(t, s, c, isolated), isolated).startswith("UNCERTAIN")

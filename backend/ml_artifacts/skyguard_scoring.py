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


def score_from_knots(resid, knots):
    """Raw residual -> 0-1. `knots` are |resid| at the 50/95/99/99.5th percentile
    of clean data, so 0.40 == a 5% false-alarm rate on this component alone."""
    return clamp(np.interp(abs(float(resid)), knots, KNOT_SCORES))


def temporal_score(x, rolling_mean, rolling_std, knots):
    """Spec formula |x - mean| / std, then calibrated."""
    if rolling_std is None or not np.isfinite(rolling_std) or rolling_std < 1e-6:
        return 0.0
    return score_from_knots((x - rolling_mean) / rolling_std, knots)


def spatial_score(station_dev, neighbour_devs, knots, isolated=False):
    """Own deviation-from-climatology vs the MEAN deviation of cluster neighbours.
    Weights sum to 1 by construction, so a coherent regional move cancels out and
    scores near zero -- that is what separates 'atmosphere' from 'sensor'."""
    if isolated or not neighbour_devs:
        return 0.5
    return score_from_knots(station_dev - float(np.mean(neighbour_devs)), knots)


def cross_sensor_score(observed, preds, knots_by_param):
    """Worst physical inconsistency across the station's own sensors."""
    if not preds:
        return 0.0
    return max(score_from_knots(observed[p] - preds[p], knots_by_param[p]) for p in preds)


def fuse(t, s, c, isolated=False):
    w = W_ISOLATED if isolated else W_CLUSTERED
    return clamp(w["t"] * t + w["s"] * s + w["c"] * c)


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
    be caught structurally, on the raw readings, which is why CLAUDE.md lists
    rule 4 apart from the three score-based rules.

    primary : last few raw readings of the parameter under test
    others  : {param: readings} for the station's other sensors over the same
              window. At least one must be moving -- otherwise a genuinely calm
              hour, where nothing changes, would read as a fault.
    """
    p = np.asarray(primary, dtype=float)
    p = p[np.isfinite(p)]
    if p.size < min_len or float(np.ptp(p)) > eps:
        return False
    for vals in others.values():
        v = np.asarray(vals, dtype=float)
        v = v[np.isfinite(v)]
        if v.size >= min_len and float(np.ptp(v)) > eps:
            return True
    return False


def classify(t, s, c, final, isolated=False, flatline=False):
    """RCA rules 1-4 from CLAUDE.md. Rules 5-6 (comm-failure, corruption) stay in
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
    """
    if flatline:
        return "POSSIBLE STUCK SENSOR"
    magnitude = max(final, t)
    if magnitude < 0.40:
        return "NORMAL"
    if isolated:
        if c > 0.60:
            return "SENSOR MALFUNCTION"
        if magnitude < 0.70:
            return "SUSPICIOUS - MONITOR"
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
    """CLAUDE.md's uncertain-state check: the signals match NEITHER known pattern.

    Note this is deliberately not a spread test. Wide spread between the three
    scores is the *signature* of both canonical patterns -- a genuine regional
    event is high-temporal/low-spatial, a sensor fault is low-temporal/high-
    spatial -- so a spread test rejects precisely the two cases it should be
    classifying. Uncertainty is the fallback after both patterns fail to match.
    """
    return classify(t, s, c, fuse(t, s, c, isolated), isolated).startswith("UNCERTAIN")


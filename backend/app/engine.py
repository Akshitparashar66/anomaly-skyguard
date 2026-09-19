"""Detection engine: turns one tick of readings into scores, a verdict and
evidence. Loads the artifacts produced by ml/train_skyguard.ipynb.

Scoring logic is NOT reimplemented here -- it is imported from the
skyguard_scoring.py that ships inside the artifacts bundle, so the thresholds
running in production are literally the ones the notebook calibrated and
measured. If that file is missing the engine degrades to a no-op rather than
guessing, and says so loudly at startup.
"""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime
from typing import Any
import importlib.util
import math
import sys

from . import config


def _load_scoring():
    path = config.ARTIFACTS / "skyguard_scoring.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("skyguard_scoring", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["skyguard_scoring"] = mod
    spec.loader.exec_module(mod)
    return mod


class DetectionEngine:
    def __init__(self) -> None:
        self.sg = _load_scoring()
        self.models: dict[str, Any] = {}
        self.ready = False
        self.temporal_basis = "raw"
        self.calibration: dict[str, Any] = {}
        self._mag_knots: list[float] = []
        self._param_knots: dict[str, list[float]] = {}
        self.adapted = False
        self._obs: deque = deque(maxlen=config.ADAPT_WINDOW)
        self._since_adapt = 0
        # One longer than the window: _rolling() drops the current reading, and
        # the notebook's rolling(24).shift(1) averages the 24 readings BEFORE
        # the one being scored. A maxlen of exactly ROLLING_WINDOW leaves 23 and
        # quietly scores against a shorter window than the knots were measured on.
        self.history: dict[str, deque] = defaultdict(
            lambda: deque(maxlen=config.ROLLING_WINDOW + 1))
        self.recent: dict[str, deque] = defaultdict(lambda: deque(maxlen=config.SHAPE_WINDOW))
        self.last_seen: dict[str, datetime] = {}
        self._last_devs: dict[str, dict[str, float]] = {}
        self._last_ts: datetime | None = None
        # Per-tick cross-sensor results, and the neighbours they disqualify as
        # spatial references. Rebuilt every tick by score_tick().
        self._cross: dict[tuple[str, str], tuple[float, float]] = {}
        self._unreliable: dict[str, set[str]] = {}
        self._load_models()

    def _load_models(self) -> None:
        path = config.ARTIFACTS / "models.joblib"
        if self.sg is None or not path.exists():
            print(f"[engine] artifacts missing in {config.ARTIFACTS} -- scoring disabled.\n"
                  f"[engine] unzip skyguard_artifacts.zip there, then restart.")
            return
        import joblib
        self.models = joblib.load(path)
        self.ready = True
        # Old artifact bundles calibrated the temporal knots on the raw rolling
        # window. Running the de-seasonalised path against those knots would
        # inflate every score, so the basis travels with the artifacts and the
        # engine matches whatever it was given.
        self.temporal_basis = self.models.get("temporal_basis", "raw")
        if self.temporal_basis != "climatology_adjusted":
            print("[engine] temporal knots use the legacy raw-window basis; "
                  "re-run ml/train_skyguard.ipynb for the "
                  "climatology-adjusted calibration")
        print(f"[engine] loaded {len(self.models.get('cross', {}))} cross-sensor models, "
              f"{len(self.models.get('spatial', {}))} spatial, "
              f"{len(self.models.get('temporal', {}))} temporal")
        self._apply_core_only()
        self._load_calibration()

    def _apply_core_only(self) -> None:
        """Swap in the cross-sensor models restricted to the three core parameters.

        SIH26073 specifies detection "using only" temperature, pressure and
        relative humidity, and this build carries nothing else. The base bundle's
        cross-sensor models were fitted with wind and rainfall among their
        predictors, so they cannot be used here at all: a reading that no longer
        carries wind makes _cross_pred return None for every station, and the
        consistency channel would silently read 0.00 everywhere -- the quietest
        possible way for a third of the detector to stop working.

        Only the CROSS-SENSOR models are overlaid. The temporal channel is a
        rolling z-score of a parameter against its own history and the spatial
        channel compares one parameter across stations; neither ever touched
        wind, so their knots carry over from the base bundle unchanged.
        """
        path = config.ARTIFACTS / "models_core3.joblib"
        if not path.exists():
            # Refuse rather than degrade. Scoring is already disabled when the
            # base bundle is missing; a cross-sensor channel pinned at zero would
            # keep the dashboard looking alive while reporting a detector that is
            # not the one this system was measured as.
            self.ready = False
            print(f"[engine] {path.name} is missing -- scoring disabled.\n"
                  f"[engine] The base cross-sensor models predict from wind and "
                  f"rainfall, which this build does not carry. Generate the "
                  f"three-parameter overlay first:\n"
                  f"[engine]   python ml/train_core3.py")
            return
        import joblib
        overlay = joblib.load(path)
        self.models["cross"] = overlay["cross"]
        self.models["cross_cols"] = overlay["cross_cols"]
        print(f"[engine] scoring {config.MODELED} only; cross-sensor "
              f"predictors {overlay['cross_cols']['temp']}")

    def _load_calibration(self) -> None:
        """Station-level calibration. See calibration.py for why it is required:
        the per-channel knots describe ONE parameter's channel, and the engine
        decides on the worst of four. Without this the bands overstate their own
        false-alarm rate by roughly five times."""
        from . import calibration
        try:
            self.calibration = calibration.load_or_build(self.models)
        except Exception as e:                      # noqa: BLE001
            print(f"[engine] station calibration unavailable ({e}); "
                  f"falling back to raw per-channel thresholds")
            self.calibration = {}
        self._mag_knots = self.calibration.get("magnitude_knots") or []
        self._param_knots = self.calibration.get("param_knots") or {}
        if self._mag_knots:
            w = self.calibration.get("window", {})
            print(f"[engine] station calibration on {w.get('hours')}h of held-out "
                  f"clean data ({w.get('from')} -> {w.get('to')}); "
                  f"magnitude knots {[round(v, 3) for v in self._mag_knots]}")
        else:
            csv = config.REPLAY_CSV
            why = ("replay CSV not found at " + str(csv) if not csv.exists()
                   else "not enough clean held-out data in the window")
            print(f"[engine] WARNING: no station calibration ({why}).\n"
                  f"[engine] Severity bands will over-report by roughly 5x -- the "
                  f"engine compares a worst-of-four statistic against cutoffs "
                  f"measured for a single channel. Scores stay clamped to 0-1 but "
                  f"the bands do not mean their stated false-alarm rate.")

    def _calibrate(self, value: float, knots: list[float],
                   headroom: bool = False) -> float:
        """Raw statistic -> calibrated 0-1 through clean-data quantiles. Identity
        when no calibration is available, so the system degrades loudly but
        keeps running."""
        if not knots:
            return value
        return float(self.sg.score_from_knots(value, knots, headroom))

    # -- validation ----------------------------------------------------------
    def validate(self, reading: dict[str, Any]) -> list[str]:
        """RCA rules 5-6: structural problems answered without any scoring."""
        problems = []
        for p in config.PARAMS:
            v = reading.get(p)
            if v is None or (isinstance(v, float) and math.isnan(v)):
                problems.append(f"{p}:missing")
                continue
            lo, hi = config.PHYS[p]
            if not (lo <= v <= hi):
                problems.append(f"{p}:out-of-range")
        return problems

    # -- feature helpers -----------------------------------------------------
    @staticmethod
    def _time_feats(ts: datetime) -> dict[str, float]:
        doy = ts.timetuple().tm_yday
        return {"h_sin": math.sin(2 * math.pi * ts.hour / 24),
                "h_cos": math.cos(2 * math.pi * ts.hour / 24),
                "d_sin": math.sin(2 * math.pi * doy / 365),
                "d_cos": math.cos(2 * math.pi * doy / 365)}

    def _rolling(self, station: str, param: str) -> tuple[float | None, float | None]:
        """Mean/std of the readings BEFORE the current one, matching the notebook's
        .shift(1) -- scoring a reading against a window that already contains it
        drags the mean toward the anomaly and blunts the signal."""
        hist = list(self.history[station])[:-1]
        deseason = self.temporal_basis == "climatology_adjusted"
        vals: list[float] = []
        for w in hist:
            v = w.get(param)
            if v is None:
                continue
            if deseason:
                # A raw 24h window in NW India has std ~3.8C that is almost
                # entirely the day/night swing, so a genuine 10C departure
                # from seasonal normal scores only z=2.6 and a real regional
                # event never reaches its own severity band. Removing each
                # reading's (month, hour) climatology leaves ~2.7C of actual
                # short-term variability and the same event scores z=3.8.
                c = self._clim(station, param, w["timestamp"])
                if c is None:
                    continue
                v = v - c
            vals.append(v)
        if len(vals) < config.MIN_HISTORY:
            return None, None
        n = len(vals)
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / max(n - 1, 1)
        return mean, math.sqrt(var)

    def _temporal_value(self, station: str, param: str, value: float,
                        ts: datetime) -> float | None:
        """The current reading expressed on the same basis as its window."""
        if self.temporal_basis != "climatology_adjusted":
            return value
        c = self._clim(station, param, ts)
        return None if c is None else value - c

    def _clim(self, station: str, param: str, ts: datetime) -> float | None:
        tbl = self.models.get("clim", {}).get(param)
        if tbl is None:
            return None
        try:
            return float(tbl.loc[(ts.month, ts.hour), station])
        except (KeyError, TypeError):
            return None

    def _cross_pred(self, station: str, param: str, reading: dict[str, Any],
                    tfeat: dict[str, float]) -> float | None:
        entry = self.models.get("cross", {}).get((station, param))
        if entry is None:
            return None
        model, _knots = entry
        cols = self.models["cross_cols"][param]
        row = []
        for c in cols:
            v = tfeat.get(c) if c in tfeat else reading.get(c)
            if v is None:
                return None
            row.append(float(v))
        # Fitted on a DataFrame, so predict on one -- a bare list triggers a
        # feature-name warning on every single reading.
        import pandas as pd
        return float(model.predict(pd.DataFrame([row], columns=cols))[0])


    # -- corrected value estimation (spec objective 7) -----------------------
    # Verdicts where the SENSOR is the thing at fault, so substituting a modelled
    # value is the right thing to offer. Deliberately excludes POTENTIAL GENUINE
    # METEOROLOGICAL EVENT: there the reading is correct and the atmosphere moved,
    # and "correcting" it would erase the very observation the network exists to
    # capture. Also excludes UNCERTAIN and SUSPICIOUS -- proposing a replacement
    # asserts a fault the detector has explicitly declined to assert.
    CORRECTABLE = {"SENSOR MALFUNCTION", "POSSIBLE STUCK SENSOR",
                   "DATA CORRUPTION", "COMMUNICATION FAILURE"}

    def _corrected(self, station: str, param: str, cause: str, pred: float | None,
                   ts: datetime, devs: dict[str, dict[str, float]]) -> dict[str, Any] | None:
        """A defensible replacement for a reading its own verdict says is wrong.

        Three estimators in falling order of preference, because they fail in
        different circumstances:

        1. cross-sensor -- the station's OTHER sensors plus time-of-year predict
           this one. Strongest estimate available, and valid precisely in the
           case that matters: one sensor has failed while its companions have not.
        2. spatial -- this station's own climatology plus the mean deviation its
           cluster neighbours are currently showing. Used when the reading is
           absent entirely (a comm failure leaves no companion values to predict
           from) or no cross-sensor model exists.
        3. climatology -- the (month, hour) normal. Always available, weakest;
           it knows the season but nothing about today.

        The uncertainty quoted is the 95th percentile of that estimator's OWN
        clean residual, measured on held-out data -- so it is an honest interval
        rather than a round number. Nothing here is ever written back over the
        stored reading: the raw observation is preserved and the correction
        travels beside it as advice. Destroying an original observation because a
        model disagreed with it is not something a meteorological archive can
        undo later.
        """
        if cause not in self.CORRECTABLE:
            return None
        unit = config.UNITS.get(param, "")

        if pred is not None:
            entry = self.models.get("cross", {}).get((station, param))
            band = float(entry[1][1]) if entry and len(entry[1]) > 1 else None
            return {"value": round(float(pred), 2), "method": "cross-sensor",
                    "uncertainty": round(band, 2) if band else None, "unit": unit,
                    "basis": "predicted from this station's other sensors and time of year"}

        clim = self._clim(station, param, ts)
        if clim is None:
            return None

        nb = [devs[n][param] for n in config.NEIGHBORS[station]
              if param in devs.get(n, {})]
        if nb:
            knots = self.models.get("spatial", {}).get((station, param))
            band = float(knots[1]) if knots and len(knots) > 1 else None
            val = clim + sum(nb) / len(nb)
            names = ", ".join(config.STATIONS[n][0] for n in config.NEIGHBORS[station])
            return {"value": round(float(val), 2), "method": "spatial",
                    "uncertainty": round(band, 2) if band else None, "unit": unit,
                    "basis": f"this station's seasonal normal shifted by the departure "
                             f"currently observed at {names}"}

        return {"value": round(float(clim), 2), "method": "climatology",
                "uncertainty": None, "unit": unit,
                "basis": "this station's (month, hour) seasonal normal - no other "
                         "evidence available"}

    # -- explainability ------------------------------------------------------
    def _contributions(self, t: float, s: float, c: float,
                       isolated: bool) -> list[dict[str, Any]]:
        """Exact per-channel attribution of the fused score.

        SIH26073 lists SHAP/LIME as preferable. Both are approximations of
        Shapley values, and for an ADDITIVE model the Shapley value has a closed
        form -- no sampling and no surrogate model needed. Fusion here is
        f(x) = sum_i w_i x_i, so

            phi_i = w_i * (x_i - E[x_i])

        exactly. The baseline E[x_i] is 0.00 for the temporal and cross-sensor
        channels by construction: each channel's calibration maps the MEDIAN
        clean residual to 0.00, so a typical clean reading contributes nothing.
        An isolated station's spatial channel is pinned at a constant 0.5, so its
        baseline is 0.5 and it attributes exactly zero -- which is correct, and
        is the honest statement that the channel carries no information there.

        This is SHAP's guarantee (efficiency, symmetry, dummy) obtained exactly
        rather than estimated, and it is cheap enough to attach to every alert
        instead of to a notebook cell.
        """
        sg = self.sg
        w = sg.W_ISOLATED if isolated else sg.W_CLUSTERED
        base_s = 0.5 if isolated else 0.0
        raw = {"temporal": w["t"] * t,
               "spatial": w["s"] * (s - base_s),
               "cross_sensor": w["c"] * c}
        total = sum(abs(v) for v in raw.values())
        out = [{"channel": k, "score": round(v0, 3), "weight": wt,
                "contribution": round(v, 3),
                "share": round(abs(v) / total, 3) if total > 1e-12 else 0.0}
               for (k, v), v0, wt in zip(raw.items(), (t, s, c),
                                         (w["t"], w["s"], w["c"]))]
        out.sort(key=lambda d: abs(d["contribution"]), reverse=True)
        return out

    def _anomaly_shape(self, station: str, sc: dict[str, Any], problems: list[str],
                       flat: bool, isolated: bool) -> str:
        """The SHAPE of the anomaly, which is a different question from its cause.

        DESIGN_NOTES.md keeps `alert_type` and `likely_cause` as separate fields, and
        the operator Override vocabulary keys off the shape, not the verdict.
        The detector has no foreknowledge of any injection, so this is inferred
        from the scores and the station's recent trajectory.
        """
        if any(p.endswith(":out-of-range") for p in problems):
            return "Corruption"
        if all(p.startswith("all:") for p in problems) and problems:
            return "Comm-failure"
        if flat:
            return "Stuck"
        # A coherent cluster-wide move with the station's own history departing:
        # neighbours went with it, so the shape is weather, not a sensor.
        if not isolated and sc["spatial_score"] < 0.35 and sc["temporal_score"] >= 0.55:
            return "Regional-event"
        # Drift is a TREND, not a level. Testing "most of the window is already
        # elevated" misses it, because a ramp spends its early readings below any
        # alerting bar -- which is exactly what makes drift the hard case. So
        # compare the tail of the window against its head: a rising trajectory
        # over a persistently non-quiet window is a drift; a spike is one reading
        # standing alone with normal readings on both sides of it.
        #
        # The trend is measured on the UNCLAMPED statistic. Measured on the
        # clamped score a drift announces itself for a few readings and then
        # stops: once the ramp pushes the score to 1.00 the whole window reads
        # 1.00, late - early collapses to zero, and the shape flips back to
        # "Spike" exactly when the fault is most severe. Observed on an injected
        # drift at Jaipur -- Drift through tick 11, then Spike at 12 and 13,
        # while the raw statistic was still climbing 2.02 -> 2.66 -> 3.20 ->
        # 3.67. The alert therefore ended its life offering the operator the
        # event-shaped Override reasons for a ramping sensor.
        hist = list(self.recent[station])
        if len(hist) >= config.SHAPE_WINDOW:
            third = max(1, len(hist) // 3)
            early = sum(v[1] for v in hist[:third]) / third
            late = sum(v[1] for v in hist[-third:]) / third
            active = sum(1 for v in hist if v[0] >= 0.20)
            # Threshold expressed against the calibrated spread rather than as a
            # bare constant, because the raw statistic has no fixed scale: a
            # tenth of the distance from a typical clean reading to the
            # Suspicious cutoff.
            span = ((self._mag_knots[1] - self._mag_knots[0])
                    if len(self._mag_knots) >= 2 else 1.0)
            if active >= len(hist) * 0.6 and late - early >= 0.10 * span:
                return "Drift"
        return "Spike"

    # -- the main entry point ------------------------------------------------
    def score_tick(self, readings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Score a whole tick at once. Spatial comparison needs every station's
        value at the same instant, which is why ticks are the unit of work."""
        for r in readings:
            self.history[r["station_id"]].append(r)
            self.last_seen[r["station_id"]] = r["timestamp"]

        devs: dict[str, dict[str, float]] = {}
        for r in readings:
            s, ts = r["station_id"], r["timestamp"]
            devs[s] = {}
            for p in config.MODELED:
                c = self._clim(s, p, ts)
                if c is not None and r.get(p) is not None:
                    devs[s][p] = r[p] - c

        # Cross-sensor BEFORE spatial, because spatial depends on it.
        #
        # A station's spatial score compares its own departure from climatology
        # against the MEAN departure of its neighbours. That mean is not robust:
        # a neighbour whose sensor is broken carries its fault straight into the
        # reference, and every other station in the cluster is then measured
        # against a corrupted baseline. Observed on an injected drift at Jaipur:
        # by the 14th reading Delhi's spatial score was pinned at 1.00 and
        # Chandigarh had climbed to 0.90, with nothing wrong with either of them.
        # One failing sensor was enough to make its whole cluster read as faulty,
        # which is precisely the false-alarm behaviour the spec's own example use
        # case rules out ("while neighbouring stations show normal conditions").
        #
        # The cross-sensor channel is the right filter because it needs no
        # neighbours at all -- it asks only whether a station's own sensors agree
        # with each other -- so using it to vet the neighbour list is not
        # circular. A station in genuine regional weather stays internally
        # consistent and is kept, which is what lets a real event still cancel;
        # a station with a failing sensor is internally inconsistent and is
        # dropped.
        self._cross: dict[tuple[str, str], tuple[float, float]] = {}
        unreliable: dict[str, set[str]] = {p: set() for p in config.MODELED}
        if self.ready:
            for r in readings:
                s, ts = r["station_id"], r["timestamp"]
                tfeat = self._time_feats(ts)
                for p in config.MODELED:
                    if r.get(p) is None:
                        continue
                    pred = self._cross_pred(s, p, r, tfeat)
                    if pred is None:
                        continue
                    knots = self.models["cross"][(s, p)][1]
                    c_h = self.sg.score_from_knots(r[p] - pred, knots, headroom=True)
                    self._cross[(s, p)] = (pred, c_h)
                    if min(c_h, 1.0) > config.NEIGHBOUR_TRUST_MAX:
                        unreliable[p].add(s)
        self._unreliable = unreliable

        # Kept for impute(): a station that transmitted nothing is never scored,
        # so it never reaches _score_one, but its neighbours in THIS tick are
        # exactly the evidence needed to estimate what it would have reported.
        self._last_devs = devs
        self._last_ts = next((r["timestamp"] for r in readings), None)

        out = []
        for r in readings:
            out.append(self._score_one(r, devs))
        self._observe(out)
        return out

    def impute(self, station: str, param: str,
               ts: datetime | None = None) -> dict[str, Any] | None:
        """Estimate a reading for a station that sent nothing this tick.

        Comm failure is decided structurally, before scoring, so the station has
        no reading to score and never enters _score_one. It is also the case
        where a corrected estimate is most useful: the gap in the archive is
        unambiguous, and the neighbours that did report are uncontaminated by
        whatever took the station off the air.
        """
        if not self.ready:
            return None
        ts = ts or getattr(self, "_last_ts", None)
        if ts is None:
            return None
        return self._corrected(station, param, "COMMUNICATION FAILURE", None, ts,
                               getattr(self, "_last_devs", {}) or {})

    def reset_history(self) -> None:
        """Drop per-station rolling state after a discontinuity in the feed.

        Scoring across a seam -- a replay loop, a long outage, a backfill --
        compares readings that are not adjacent in time. Every station trips at
        once and the whole map goes red for a window's worth of ticks. The
        calibration sample is deliberately NOT cleared: it describes the
        detector's behaviour, which the seam has not changed.
        """
        self.history.clear()
        self.recent.clear()
        self.last_seen.clear()

    # -- adaptive recalibration ----------------------------------------------
    def _observe(self, scored: list[dict[str, Any]]) -> None:
        """Keep the severity bands honest as conditions move away from the
        window they were calibrated on.

        Only structurally clean readings are sampled. A reading that is frozen,
        out of range or missing is excluded because its score is a floor the
        pipeline imposed, not a measurement of ordinary variation -- feeding
        those back would ratchet the thresholds upward every time a sensor
        broke.
        """
        if not (config.ADAPT_ENABLED and self._mag_knots):
            return
        for sc in scored:
            if sc.get("warming_up") or sc.get("problems") or sc.get("flatline"):
                continue
            # A station the detector has already judged to be FAULTY is not
            # clean traffic, and letting it back into the calibration sample is
            # how an adaptive threshold ends up masking the thing it exists to
            # report. Measured: a sustained drift at one station pushed the 99th
            # and 99.5th percentile knots from 1.6/2.2 to 10.7/13.6 -- after
            # which nothing short of that same drift could ever reach Critical
            # again.
            #
            # DESIGN_NOTES.md argues the window is long enough that one faulty station
            # is capped at 1/8 of the sample. True for the median; not true for
            # the upper knots, which live in the top 1% of the sample and so sit
            # entirely inside that station's contribution.
            #
            # Excluding by verdict is mildly circular -- the verdict came from
            # these thresholds -- but it is self-correcting in the safe
            # direction: exclusion can only remove large values, which lowers
            # the knots and makes the detector MORE sensitive, never less. A
            # genuine weather event is not excluded, because its verdict is not
            # a fault.
            if sc.get("likely_cause") in self.CORRECTABLE:
                continue
            raw = sc.get("_raw_magnitude")
            if raw is not None:
                self._obs.append(float(raw))

        self._since_adapt += 1
        if (self._since_adapt >= config.ADAPT_EVERY_TICKS
                and len(self._obs) >= config.ADAPT_MIN_SAMPLES):
            self._since_adapt = 0
            self._refresh_knots()

    def _refresh_knots(self) -> None:
        import numpy as np
        from .calibration import KNOT_Q
        v = np.asarray(self._obs, dtype=float)
        v = v[np.isfinite(v)]
        if v.size < config.ADAPT_MIN_SAMPLES:
            return
        k = [float(x) for x in np.percentile(v, KNOT_Q)]
        for i in range(1, len(k)):
            k[i] = max(k[i], k[i - 1] + 1e-6)
        self._mag_knots = k
        self.adapted = True
        print(f"[engine] recalibrated severity bands on {v.size} recent clean "
              f"readings; magnitude knots {[round(x, 3) for x in k]}")

    def _score_one(self, r: dict[str, Any],
                   devs: dict[str, dict[str, float]]) -> dict[str, Any]:
        s, ts = r["station_id"], r["timestamp"]
        isolated = not config.NEIGHBORS[s]
        problems = self.validate(r)

        warming = len(self.history[s]) <= config.MIN_HISTORY
        base = {"station_id": s, "timestamp": ts, "reading": r,
                "problems": problems, "isolated": isolated,
                "warming_up": warming}

        if not self.ready:
            return {**base, "temporal_score": 0.0, "spatial_score": 0.5,
                    "cross_sensor_score": 0.0, "final_score": 0.0,
                    "severity": "Normal", "confidence": 50.0,
                    "likely_cause": "SCORING DISABLED - artifacts not loaded",
                    "parameter": "temp", "evidence": [], "flatline": False,
                    "alert_type": "Spike", "per_param": {}}

        sg = self.sg

        # Structural: RCA rule 4, on a SHORT trailing window. The full rolling
        # history still holds pre-fault variation, so a freeze that started two
        # readings ago has a non-zero range across 24 readings and hides.
        window = list(self.history[s])[-config.FLATLINE_WINDOW:]
        flat_param = None
        for p in config.MODELED:
            prim = [w[p] for w in window if w.get(p) is not None]
            others = {q: [w[q] for w in window if w.get(q) is not None]
                      for q in config.MODELED if q != p}
            if sg.is_flatline(prim, others,
                              min_len=config.FLATLINE_MIN_RUN.get(p, 5)):
                flat_param = p
                break

        cands: dict[str, dict[str, Any]] = {}
        per_param: dict[str, float] = {}
        pp_head: dict[str, float] = {}          # unclamped, station statistic only
        for p in config.MODELED:
            if r.get(p) is None:
                continue
            # Each channel is computed once WITH headroom, then clamped for
            # display. Clamping is exact below the top knot, so the published
            # score is unchanged; the unclamped value exists only so the
            # station-level maximum stays ordered in the tail and can be
            # calibrated at all.
            mean, std = self._rolling(s, p)
            tv = self._temporal_value(s, p, r[p], ts)
            t_h = (sg.temporal_score(tv, mean, std, self.models["temporal"][(s, p)],
                                     headroom=True)
                   if mean is not None and tv is not None else 0.0)

            measured = False
            if isolated or p not in devs.get(s, {}):
                sp_h = 0.5
            else:
                # Only neighbours whose own sensors currently agree with each
                # other. If every neighbour is itself suspect the station is
                # treated as isolated for this parameter -- a neutral 0.5 and a
                # reduced weight, which is the honest statement that no usable
                # spatial evidence exists right now.
                nb = [devs[n][p] for n in config.NEIGHBORS[s]
                      if p in devs.get(n, {})
                      and n not in self._unreliable.get(p, ())]
                sp_h = sg.spatial_score(devs[s][p], nb,
                                        self.models["spatial"].get((s, p), [0, 1, 2, 3]),
                                        isolated=not nb, headroom=True)
                measured = bool(nb)

            pred, c_h = self._cross.get((s, p), (None, 0.0))

            t, sp, c = (min(t_h, 1.0), min(sp_h, 1.0), min(c_h, 1.0))

            # Fuse, then lift by this parameter's OWN temporal channel before
            # calibrating. A genuine regional event drives spatial and
            # cross-sensor to ~0 by definition, so its fused score caps out low
            # and RCA rule 2 would be unreachable; the event's magnitude lives
            # in the temporal channel.
            raw = max(sg.fuse(t_h, sp_h, c_h, isolated, clamp_result=False), t_h)
            # Calibrated against THIS parameter's own clean spread. The four
            # parameters do not share a residual scale, so an uncalibrated
            # comparison is won by whichever sensor is noisiest rather than by
            # whichever is genuinely most unusual.
            head = self._calibrate(raw, self._param_knots.get(f"{s}|{p}", []),
                                   headroom=True)
            score = min(head, 1.0)
            pp_head[p] = head
            # Every parameter's score is kept, not just the worst. An alert is
            # keyed on station+parameter, so reporting only the worst parameter
            # leaves an alert raised on humidity with no way to ever see another
            # humidity reading once temp becomes the worst -- it stays open for
            # the life of the process no matter how healthy that sensor gets.
            cands[p] = {"parameter": p, "temporal_score": round(t, 3),
                        "spatial_score": round(sp, 3),
                        "cross_sensor_score": round(c, 3),
                        "final_score": round(score, 3), "expected": pred,
                        # 0.5 is both a real score and the neutral value used
                        # when there is no neighbour data. Without this flag the
                        # evidence line reported "neighbours moved coherently"
                        # for a station whose neighbours had not reported at all.
                        "spatial_measured": measured}
            per_param[p] = round(score, 3)

        if not cands:
            best = {"parameter": "temp", "temporal_score": 0.0, "spatial_score": 0.5,
                    "cross_sensor_score": 0.0, "final_score": 0.0, "expected": None,
                    "spatial_measured": False}
            magnitude = raw_magnitude = 0.0
        else:
            # Rank on the unclamped value: several parameters can sit at exactly
            # 1.00 once clamped, and the tie would be broken by dict order
            # rather than by which sensor is actually worst.
            best = cands[max(pp_head, key=lambda k: pp_head[k])]
            # The station-level statistic is a MAXIMUM over four parameters, so
            # it needs its own calibration -- comparing a max-of-four against
            # cutoffs measured for one channel is the multiple-comparisons
            # error, and it is what made 24.5% of clean readings flag as
            # Suspicious or worse. Calibrated here, a band means what DESIGN_NOTES.md
            # says it means: 0.40 = 5% of clean readings, 0.70 = 1%.
            raw_magnitude = max(pp_head.values())
            # Clamped unconditionally. _calibrate is the identity when no
            # calibration could be built, and the statistic it passes through is
            # an unbounded maximum of headroom-extended channel scores -- a
            # reading was observed publishing final_score = 395.99 with a
            # severity of "Critical". A published score is a probability
            # statement on a 0-1 scale that the severity bands, the confidence
            # formula and the dashboard all read; degrading loudly means saying
            # so at startup, not emitting numbers off the end of the scale.
            magnitude = min(self._calibrate(raw_magnitude, self._mag_knots), 1.0)

        # Round BEFORE classifying, not after. The verdict and the severity badge
        # have to be derived from the identical number: rounding afterwards let a
        # magnitude of 0.3996 be classified NORMAL and then displayed as 0.400,
        # which the severity bands read as Suspicious.
        magnitude = round(magnitude, 3)
        cause = sg.classify(best["temporal_score"], best["spatial_score"],
                            best["cross_sensor_score"], magnitude, isolated,
                            flatline=flat_param is not None, magnitude=magnitude)
        if "out-of-range" in " ".join(problems):
            cause = "DATA CORRUPTION"
            magnitude = min(max(magnitude, 0.95), 1.0)
        if flat_param:
            # Report the FROZEN sensor's own channel scores. Renaming the
            # parameter while keeping another sensor's temporal/spatial/cross
            # values produced alerts whose evidence described a different sensor
            # than the one they named.
            best = cands.get(flat_param, {**best, "parameter": flat_param})
            # A frozen sensor scores near zero by construction -- there is no
            # deviation to measure. Without a floor the alert would render as
            # "Normal", which is exactly the wrong thing to show an operator.
            magnitude = max(magnitude, 0.75)
            per_param[flat_param] = max(per_param.get(flat_param, 0.0), 0.75)

        # Severity, confidence, the verdict's band gate and the score on the map
        # are now all read off this one number. Scoring severity off the fused
        # value while gating the verdict off a different one produced rows
        # labelled "Normal" beside a verdict of "POSSIBLE STUCK SENSOR".
        magnitude = round(magnitude, 3)
        best = {**best, "final_score": magnitude}

        # Recorded BEFORE the shape is inferred so the trajectory includes the
        # reading being classified. Both forms are kept: the clamped score for
        # "is this reading elevated at all", the raw one for "is it still
        # climbing", which saturation would otherwise hide.
        self.recent[s].append((magnitude, raw_magnitude))
        shape = self._anomaly_shape(s, best, problems, flat_param is not None, isolated)
        contributions = self._contributions(best["temporal_score"],
                                            best["spatial_score"],
                                            best["cross_sensor_score"], isolated)
        correction = self._corrected(s, best["parameter"], cause,
                                     best.get("expected"), ts, devs)
        return {**base, **best, "per_param": per_param,
                # Pre-calibration statistic, kept so the bands can be re-derived
                # from live traffic. Internal: stripped before the wire.
                "_raw_magnitude": raw_magnitude,
                "severity": sg.severity(magnitude),
                "confidence": round(sg.confidence(magnitude), 1),
                "likely_cause": cause, "alert_type": shape,
                "flatline": flat_param is not None,
                "contributions": contributions,
                "correction": correction,
                "evidence": self._evidence(s, best, flat_param, problems,
                                           contributions, correction)}

    def _evidence(self, station: str, sc: dict,
                  flat_param: str | None, problems: list[str],
                  contributions: list[dict] | None = None,
                  correction: dict | None = None) -> list[str]:
        p = sc["parameter"]
        unit = config.UNITS.get(p, "")
        ev = []
        if flat_param:
            ev.append(f"{flat_param} has not changed across the last "
                      f"{len(self.history[station])} readings while other sensors moved")
        if problems:
            ev.append("validation: " + ", ".join(problems))
        ev.append(f"temporal deviation from this station's own recent history "
                  f"scores {sc['temporal_score']:.2f}")
        if config.NEIGHBORS[station] and sc.get("spatial_measured"):
            dropped = [n for n in config.NEIGHBORS[station]
                       if n in self._unreliable.get(p, ())]
            usable = [n for n in config.NEIGHBORS[station] if n not in dropped]
            if dropped:
                names = ", ".join(config.STATIONS[n][0] for n in dropped)
                ev.append(f"excluded {names} from the spatial reference: its own "
                          f"sensors disagree with each other, so it cannot serve "
                          f"as a baseline")
            if usable:
                nb = ", ".join(config.STATIONS[n][0] for n in usable)
                verdict = ("neighbours did NOT move with it" if sc["spatial_score"] > 0.6
                           else "neighbours moved coherently")
                ev.append(f"vs {nb}: {verdict} (spatial {sc['spatial_score']:.2f})")
            else:
                ev.append("no trustworthy neighbours this reading - spatial "
                          "evidence unavailable, cross-sensor consistency used instead")
        elif config.NEIGHBORS[station]:
            excluded = [n for n in config.NEIGHBORS[station]
                        if n in self._unreliable.get(p, ())]
            if excluded:
                names = ", ".join(config.STATIONS[n][0] for n in excluded)
                ev.append(f"every neighbour was excluded from the spatial "
                          f"reference ({names}: own sensors disagree with each "
                          f"other) - cross-sensor consistency used instead")
            else:
                ev.append("neighbours did not report this reading - spatial "
                          "evidence unavailable, cross-sensor consistency used "
                          "instead")
        else:
            ev.append("no cluster neighbours - spatial evidence unavailable, "
                      "cross-sensor consistency used instead")
        if sc.get("expected") is not None:
            ev.append(f"other sensors imply {p} should read "
                      f"{sc['expected']:.1f}{unit} (cross-sensor {sc['cross_sensor_score']:.2f})")
        # Which channel actually drove the number, stated as a share rather than
        # left for the operator to infer from three scores.
        if contributions:
            top = contributions[0]
            if top["share"] > 0:
                ev.append(f"{top['channel'].replace('_', '-')} evidence accounts for "
                          f"{top['share']:.0%} of the fused score "
                          f"({top['weight']:.2f} weight x {top['score']:.2f})")
        if correction:
            band = (f" +/-{correction['uncertainty']:.1f}{correction['unit']}"
                    if correction.get("uncertainty") else "")
            ev.append(f"suggested corrected value {correction['value']:.1f}"
                      f"{correction['unit']}{band} "
                      f"({correction['method']}: {correction['basis']})")
        return ev


RECOMMENDED = {
    "SENSOR MALFUNCTION": "Dispatch a field technician to inspect and recalibrate the sensor. "
                          "Exclude this station from regional analysis until resolved.",
    "POTENTIAL GENUINE METEOROLOGICAL EVENT": "Cross-check against the regional forecast and "
                                              "issue a weather advisory if corroborated. No "
                                              "maintenance action required.",
    "POSSIBLE STUCK SENSOR": "Sensor output is frozen. Power-cycle the station and verify the "
                             "data logger; readings since the freeze are unusable.",
    "COMMUNICATION FAILURE": "No data received within the expected interval. Check station "
                             "uplink and power before assuming sensor failure.",
    "DATA CORRUPTION": "Reading is outside the sensor's physical range. Quarantine the value "
                       "and inspect the data logger.",
    "UNCERTAIN - OPERATOR REVIEW": "Signals disagree with no clear pattern. Manual review "
                                   "recommended before any action is taken.",
    "SUSPICIOUS - MONITOR": "Deviation is real but below the action threshold. Continue "
                            "monitoring; no dispatch warranted yet.",
    "NORMAL": "No action required.",
}

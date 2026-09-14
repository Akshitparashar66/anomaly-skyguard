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
        self._load_calibration()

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
            print("[engine] WARNING: no station calibration -- severity bands will "
                  "over-report. Provide the replay CSV to calibrate.")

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


    def _anomaly_shape(self, station: str, sc: dict[str, Any], problems: list[str],
                       flat: bool, isolated: bool) -> str:
        """The SHAPE of the anomaly, which is a different question from its cause.

        CLAUDE.md keeps `alert_type` and `likely_cause` as separate fields, and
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

        by_station = {r["station_id"]: r for r in readings}
        devs: dict[str, dict[str, float]] = {}
        for r in readings:
            s, ts = r["station_id"], r["timestamp"]
            devs[s] = {}
            for p in config.MODELED:
                c = self._clim(s, p, ts)
                if c is not None and r.get(p) is not None:
                    devs[s][p] = r[p] - c

        out = []
        for r in readings:
            out.append(self._score_one(r, by_station, devs))
        self._observe(out)
        return out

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

    def _score_one(self, r: dict[str, Any], by_station: dict[str, dict],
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
        tfeat = self._time_feats(ts)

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

            if isolated or p not in devs.get(s, {}):
                sp_h = 0.5
            else:
                nb = [devs[n][p] for n in config.NEIGHBORS[s]
                      if p in devs.get(n, {})]
                sp_h = sg.spatial_score(devs[s][p], nb,
                                        self.models["spatial"].get((s, p), [0, 1, 2, 3]),
                                        isolated=not nb, headroom=True)

            pred = self._cross_pred(s, p, r, tfeat)
            if pred is None:
                c_h = 0.0
            else:
                knots = self.models["cross"][(s, p)][1]
                c_h = sg.score_from_knots(r[p] - pred, knots, headroom=True)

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
                        "final_score": round(score, 3), "expected": pred}
            per_param[p] = round(score, 3)

        if not cands:
            best = {"parameter": "temp", "temporal_score": 0.0, "spatial_score": 0.5,
                    "cross_sensor_score": 0.0, "final_score": 0.0, "expected": None}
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
            # Suspicious or worse. Calibrated here, a band means what CLAUDE.md
            # says it means: 0.40 = 5% of clean readings, 0.70 = 1%.
            raw_magnitude = max(pp_head.values())
            magnitude = self._calibrate(raw_magnitude, self._mag_knots)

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
            magnitude = max(magnitude, 0.95)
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
        return {**base, **best, "per_param": per_param,
                # Pre-calibration statistic, kept so the bands can be re-derived
                # from live traffic. Internal: stripped before the wire.
                "_raw_magnitude": raw_magnitude,
                "severity": sg.severity(magnitude),
                "confidence": round(sg.confidence(magnitude), 1),
                "likely_cause": cause, "alert_type": shape,
                "flatline": flat_param is not None,
                "evidence": self._evidence(s, best, cause, flat_param, problems)}

    def _evidence(self, station: str, sc: dict, cause: str,
                  flat_param: str | None, problems: list[str]) -> list[str]:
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
        if config.NEIGHBORS[station]:
            nb = ", ".join(config.STATIONS[n][0] for n in config.NEIGHBORS[station])
            verdict = ("neighbours did NOT move with it" if sc["spatial_score"] > 0.6
                       else "neighbours moved coherently")
            ev.append(f"vs {nb}: {verdict} (spatial {sc['spatial_score']:.2f})")
        else:
            ev.append("no cluster neighbours - spatial evidence unavailable, "
                      "cross-sensor consistency used instead")
        if sc.get("expected") is not None:
            ev.append(f"other sensors imply {p} should read "
                      f"{sc['expected']:.1f}{unit} (cross-sensor {sc['cross_sensor_score']:.2f})")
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

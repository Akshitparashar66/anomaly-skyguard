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
        self.history: dict[str, deque] = defaultdict(lambda: deque(maxlen=config.ROLLING_WINDOW))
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
        hist = list(self.recent[station])
        if len(hist) >= config.SHAPE_WINDOW:
            third = max(1, len(hist) // 3)
            early = sum(hist[:third]) / third
            late = sum(hist[-third:]) / third
            active = sum(1 for v in hist if v >= 0.20)
            if active >= len(hist) * 0.6 and late - early >= 0.10:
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
        return out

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
            if sg.is_flatline(prim, others):
                flat_param = p
                break

        best = None
        per_param: dict[str, float] = {}
        for p in config.MODELED:
            if r.get(p) is None:
                continue
            mean, std = self._rolling(s, p)
            tv = self._temporal_value(s, p, r[p], ts)
            t = (sg.temporal_score(tv, mean, std, self.models["temporal"][(s, p)])
                 if mean is not None and tv is not None else 0.0)

            if isolated or p not in devs.get(s, {}):
                sp = 0.5
            else:
                nb = [devs[n][p] for n in config.NEIGHBORS[s]
                      if p in devs.get(n, {})]
                sp = sg.spatial_score(devs[s][p], nb,
                                      self.models["spatial"].get((s, p), [0, 1, 2, 3]),
                                      isolated=not nb)

            pred = self._cross_pred(s, p, r, tfeat)
            if pred is None:
                c = 0.0
            else:
                knots = self.models["cross"][(s, p)][1]
                c = sg.score_from_knots(r[p] - pred, knots)

            final = sg.fuse(t, sp, c, isolated)
            cand = {"parameter": p, "temporal_score": round(t, 3),
                    "spatial_score": round(sp, 3), "cross_sensor_score": round(c, 3),
                    "final_score": round(final, 3), "expected": pred}
            # Every parameter's score is kept, not just the worst. An alert is
            # keyed on station+parameter, so reporting only the worst parameter
            # leaves an alert raised on humidity with no way to ever see another
            # humidity reading once temp becomes the worst -- it stays open for
            # the life of the process no matter how healthy that sensor gets.
            per_param[p] = round(final, 3)
            if best is None or final > best["final_score"]:
                best = cand

        if best is None:
            best = {"parameter": "temp", "temporal_score": 0.0, "spatial_score": 0.5,
                    "cross_sensor_score": 0.0, "final_score": 0.0, "expected": None}

        final = best["final_score"]
        # Severity and the RCA verdict must be read off the SAME number. The
        # verdict is band-gated on max(final, temporal) -- a genuine regional
        # event has spatial and cross-sensor near zero by definition, so `final`
        # alone caps at 0.40 and rule 2 is unreachable. Scoring severity off
        # `final` while gating the verdict off the magnitude produced rows
        # labelled "Normal" next to a verdict of "SUSPICIOUS - MONITOR", which
        # reads as a broken dashboard.
        magnitude = max(final, best["temporal_score"])
        cause = sg.classify(best["temporal_score"], best["spatial_score"],
                            best["cross_sensor_score"], final, isolated,
                            flatline=flat_param is not None)
        if "out-of-range" in " ".join(problems):
            cause = "DATA CORRUPTION"
            final = max(final, 0.95)
            magnitude = max(magnitude, final)
        if flat_param:
            best["parameter"] = flat_param
            # A frozen sensor scores near zero by construction -- there is no
            # deviation to measure. Without a floor the alert would render as
            # "Normal", which is exactly the wrong thing to show an operator.
            final = max(final, 0.75)

        best["final_score"] = round(final, 3)
        shape = self._anomaly_shape(s, best, problems, flat_param is not None, isolated)
        self.recent[s].append(final)
        return {**base, **best, "per_param": per_param,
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

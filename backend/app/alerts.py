"""Alert generation, de-duplication, station health, and email notification."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
from typing import Any
import smtplib
import threading
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .engine import RECOMMENDED
from .models import Alert, AnomalyScore, Reading, Station

SEVERITY_WEIGHT = {"Critical": 4, "High": 3, "Suspicious": 2, "Normal": 1}
NOTIFY_SEVERITIES = {"High", "Critical"}
# Causes that describe a working sensor reporting real weather -- never a fault.
NON_FAULT_CAUSES = {"POTENTIAL GENUINE METEOROLOGICAL EVENT", "NORMAL",
                    "SUSPICIOUS - MONITOR"}


class AlertService:
    def __init__(self) -> None:
        self._quality: dict[str, list[bool]] = {}
        self._clean: dict[tuple[str, str], int] = {}
        self._last_ts: dict[str, datetime] = {}
        # (timestamp, health) per station, for the degradation trend fit.
        self._health_hist: dict[str, deque] = {}
        # Trailing final_score per station -- DESIGN_NOTES.md's "average over the last
        # 24h" term of the health composite.
        self._score_hist: dict[str, deque] = {}
        # Stations whose health has been anchored to a real measurement.
        self._seeded: set[str] = set()

    # -- persistence ---------------------------------------------------------
    def persist_tick(self, db: Session, scored: list[dict[str, Any]]) -> list[Alert]:
        """Store readings + scores, then raise or update alerts.

        Round trips are the cost here, not rows. Against a hosted database the
        latency is ~650ms per round trip, and the naive shape -- add, flush, get
        Station, repeat per station -- made ~17 of them per tick, which is
        ~11 seconds of waiting on a 2 second tick budget. Everything below is
        arranged to make three: one INSERT batch for readings, one for scores,
        one commit.
        """
        fresh: list[Alert] = []

        rows = [Reading(station_id=sc["station_id"], timestamp=sc["timestamp"],
                        injected=bool(sc["reading"].get("_injected")),
                        **{p: sc["reading"].get(p) for p in config.PARAMS})
                for sc in scored]
        db.add_all(rows)
        db.flush()                      # one round trip populates every id

        db.add_all([
            AnomalyScore(
                reading_id=row.reading_id, station_id=sc["station_id"],
                timestamp=sc["timestamp"], parameter=sc["parameter"],
                temporal_score=sc["temporal_score"], spatial_score=sc["spatial_score"],
                cross_sensor_score=sc["cross_sensor_score"],
                final_score=sc["final_score"], severity_band=sc["severity"])
            for row, sc in zip(rows, scored)])

        for sc in scored:
            self._record_quality(sc)
            alert = self._upsert_alert(db, sc)
            if alert is not None:
                fresh.append(alert)

        fresh.extend(self._resolve_cleared(db, scored))
        self._update_health(db, scored)
        db.commit()
        return fresh

    def _upsert_alert(self, db: Session, sc: dict[str, Any]) -> Alert | None:
        # Nothing raised off a half-filled rolling window is trustworthy, and an
        # alert opened during warm-up outlives the warm-up.
        if sc.get("warming_up"):
            return None
        if sc["final_score"] < config.ALERT_THRESHOLD and not sc.get("flatline"):
            return None
        if sc["likely_cause"] in ("NORMAL",):
            return None

        # One open alert per station+parameter. Without this the log gains a row
        # every tick a fault persists, and the operator loses the signal.
        existing = db.scalar(
            select(Alert).where(Alert.station_id == sc["station_id"],
                                Alert.parameter == sc["parameter"],
                                Alert.status == "open")
            .order_by(Alert.timestamp.desc()))

        expected = sc.get("expected")
        obs = sc["reading"].get(sc["parameter"])
        unit = config.UNITS.get(sc["parameter"], "")
        correction = sc.get("correction") or {}
        # Half-width of the expected band. A fixed +/-2 was wrong for every
        # parameter but temperature: the clean cross-sensor residual band is
        # ~21% for humidity and ~5hPa for pressure, so a +/-2 band made ordinary
        # model error look like a gross excursion and every alert read as
        # far worse than it was. Use the estimator's own measured 95th-percentile
        # residual, and fall back to +/-2 only when no band was measured.
        band = correction.get("uncertainty")
        half = float(band) if band else 2.0
        # Centre the band on the cross-sensor prediction when there is one,
        # otherwise on whatever estimator did produce a value. Leaving it empty
        # whenever the cross-sensor model could not run told the operator
        # nothing at exactly the moment a corrected estimate existed.
        if expected is None and correction.get("value") is not None:
            expected = float(correction["value"])
        exp_range = None
        if expected is not None:
            # Clip to the sensor's physical range. An unclipped band quoted
            # "81.8-104.1%" for humidity, which is not a range any hygrometer can
            # report and reads as a bug to the operator being asked to trust it.
            lo_p, hi_p = config.PHYS.get(sc["parameter"], (float("-inf"), float("inf")))
            lo = max(expected - half, lo_p)
            hi = min(expected + half, hi_p)
            exp_range = f"{lo:.1f}-{hi:.1f}{unit}"
        change = (f"{obs - expected:+.1f}{unit}"
                  if (obs is not None and expected is not None) else None)

        if existing is not None:
            # Two different kinds of field, and conflating them was a bug.
            #
            # Score and severity are a HIGH-WATER MARK: they record how bad the
            # episode got, so they only ever rise. Never silently downgrade a
            # live alert.
            escalated = sc["final_score"] > existing.anomaly_score
            if escalated:
                existing.anomaly_score = sc["final_score"]
                existing.severity = sc["severity"]
                existing.confidence = sc["confidence"]

            # Shape, verdict and evidence are the CURRENT INTERPRETATION and
            # must be revised on every reading, not only on a new peak. An alert
            # opens on the first reading over threshold, before the fault has
            # shown what it is: a drift looks like a spike until it keeps
            # climbing, and a freeze is invisible until enough identical
            # readings accumulate. Gating revision on a rising score pinned both
            # to whatever the first noisy reading looked like -- an injected
            # freeze stayed filed as "Spike" for its whole life, which then
            # offered the operator the event-shaped Override reasons ("genuine
            # event") for a sensor that was plainly dead.
            reshaped = (sc.get("alert_type", existing.alert_type) != existing.alert_type
                        or sc["likely_cause"] != existing.likely_cause)
            existing.alert_type = sc.get("alert_type", existing.alert_type)
            existing.likely_cause = sc["likely_cause"]
            existing.recommended_action = RECOMMENDED.get(
                sc["likely_cause"], existing.recommended_action)
            existing.evidence = sc["evidence"]
            existing.observed_value = obs
            existing.change = change
            # Correction and attribution describe the reading in front of us, so
            # they belong with shape and verdict on the current-interpretation
            # side of the split, not with the high-water-mark score.
            existing.corrected_value = correction.get("value")
            existing.correction_method = correction.get("method")
            existing.contributions = sc.get("contributions") or []
            existing.expected_range = exp_range
            existing.timestamp = sc["timestamp"]
            # Only surface it when something an operator would act on changed;
            # re-broadcasting an unchanged alert every tick is noise.
            return existing if (escalated or reshaped) else None

        alert = Alert(
            station_id=sc["station_id"], timestamp=sc["timestamp"],
            severity=sc["severity"], alert_type=sc.get("alert_type", "Spike"),
            parameter=sc["parameter"], observed_value=obs,
            expected_range=exp_range, change=change,
            anomaly_score=sc["final_score"], likely_cause=sc["likely_cause"],
            confidence=sc["confidence"], evidence=sc["evidence"],
            recommended_action=RECOMMENDED.get(sc["likely_cause"], "Review manually."),
            corrected_value=correction.get("value"),
            correction_method=correction.get("method"),
            contributions=sc.get("contributions") or [],
            status="open")
        db.add(alert)
        db.flush()
        return alert

    def _resolve_cleared(self, db: Session, scored: list[dict[str, Any]]) -> list[Alert]:
        """Close alerts whose condition has gone away.

        Without this an alert is immortal: it opens when a score crosses
        ALERT_THRESHOLD and only ever escalates, so on a live feed with a few percent false-alarm
        rate every station accumulates permanently-open alerts and the dashboard
        reads as though the whole network is faulty. Measured before this: 31
        open alerts across all 8 stations while all 8 were scoring Normal.

        DESIGN_NOTES.md's health section already assumes this state exists -- "recovers
        gradually after acknowledgment/resolution".
        """
        clear_keys: list[tuple[str, str]] = []
        for sc in scored:
            for param, score in (sc.get("per_param") or {}).items():
                key = (sc["station_id"], param)
                # Closing is gated on ALERT_CLEAR_THRESHOLD, not on the score
                # that opened the alert. Sharing one boundary means an alert
                # closes the moment it stops being actionable and reopens on the
                # next noisy reading, which is the flapping the operator sees as
                # rows blinking in and out. The gap between the two is the
                # hysteresis band: raised at High, held until it is back inside
                # the ordinary 5%-of-clean-readings spread.
                if score < config.ALERT_CLEAR_THRESHOLD and not sc.get("flatline"):
                    n = self._clean.get(key, 0) + 1
                    # Fire on the transition only. Appending while the counter
                    # merely SITS above the threshold ran a full alert-table
                    # query every tick -- against a database ~650ms away, that
                    # backed the write queue up until the whole app stopped
                    # answering. The counter is pinned so it cannot re-trigger.
                    if n == config.CLEAR_READINGS:
                        clear_keys.append(key)
                    self._clean[key] = min(n, config.CLEAR_READINGS)
                else:
                    self._clean[key] = 0

        if not clear_keys:
            return []

        rows = db.scalars(
            select(Alert).where(
                Alert.status.in_(("open", "acknowledged")),
                Alert.station_id.in_({k[0] for k in clear_keys}),
                Alert.parameter.in_({k[1] for k in clear_keys}))).all()
        wanted = set(clear_keys)
        closed: list[Alert] = []
        for a in rows:
            if (a.station_id, a.parameter) in wanted:
                a.status = "resolved"
                closed.append(a)
        return closed

    # -- data quality + health (USP 7) --------------------------------------
    def _record_quality(self, sc: dict[str, Any]) -> None:
        """data_quality = valid readings / EXPECTED readings, computed live.

        Two ways to fail, and for a long time only the first was counted:

        * not valid  -- outside the sensor's physical range, or absent entirely.
        * not on schedule -- DESIGN_NOTES.md's definition is per expected reading, so
          a station reporting once every three hours on an hourly schedule has
          delivered one reading where three were due. Counting only what arrived
          scored it a perfect 100%, which is precisely backwards: an
          intermittent station looked healthier than one reporting reliably with
          a little noise. Missed slots are charged against the station.
        """
        sid = sc["station_id"]
        buf = self._quality.setdefault(sid, [])

        ts = sc.get("timestamp")
        prev = self._last_ts.get(sid)
        if isinstance(ts, datetime) and isinstance(prev, datetime):
            gap = (ts - prev).total_seconds() / 60.0
            expected = config.EXPECTED_INTERVAL_MINUTES
            if expected > 0 and gap > expected * config.LATE_TOLERANCE:
                # One entry per slot that should have been filled and was not.
                missed = min(int(gap / expected) - 1, 100)
                buf.extend([False] * max(missed, 0))
        if isinstance(ts, datetime):
            self._last_ts[sid] = ts

        buf.append(not sc["problems"])
        del buf[:-100]

    def reset_schedule(self) -> None:
        """Forget when each station last reported. Called after the feed jumps in
        time, so the seam is not charged to every station as missed slots."""
        self._last_ts.clear()

    def data_quality(self, station_id: str) -> float:
        buf = self._quality.get(station_id)
        if not buf:
            return 100.0
        return round(100.0 * sum(buf) / len(buf), 1)

    def _update_health(self, db: Session, scored: list[dict[str, Any]]) -> None:
        # One SELECT for all eight rather than db.get() per station -- that alone
        # was eight round trips a tick.
        ids = [sc["station_id"] for sc in scored]
        stations = {s.station_id: s for s in
                    db.scalars(select(Station).where(Station.station_id.in_(ids))).all()}
        for sc in scored:
            st = stations.get(sc["station_id"])
            if st is None:
                continue
            if sc.get("warming_up"):
                # A half-filled rolling window cannot produce a temporal score,
                # so a warming station reports ~0 and looks perfect. Letting
                # those into the trailing average seeds health near 100 and then
                # slides it down over the next day as real scores displace them
                # -- a decline the degradation forecast duly reported as
                # "Degrading" for every station on the map, none of which was.
                # The engine's adaptive recalibration excludes warm-up rows for
                # the same reason: they measure the pipeline, not the weather.
                continue
            quality_gap = 100.0 - self.data_quality(sc["station_id"])
            # DESIGN_NOTES.md defines this term as the AVERAGE final_score over the
            # last 24h, and using the instantaneous score instead was a real
            # defect, not an approximation: it made the anomaly term jitter with
            # every reading, so the trailing average that the degradation
            # forecast fits a line to was mostly noise.
            buf = self._score_hist.setdefault(
                sc["station_id"], deque(maxlen=config.ROLLING_WINDOW))
            buf.append(float(sc["final_score"]))
            avg_anomaly = sum(buf) / len(buf)
            # Weight chosen so the scale means something: a station pinned at the
            # top of the Critical band for a full 24h lands exactly on
            # MAINT_THRESHOLD, i.e. "service due". At 6.0 such a station bottomed
            # out at 94/100 and still rendered green, which made health_score
            # unable to distinguish a dying sensor from a healthy one -- and left
            # the degradation forecast with nothing to project.
            penalty = 0.35 * quality_gap + (100.0 - config.MAINT_THRESHOLD) * avg_anomaly
            target = max(0.0, 100.0 - penalty)
            sid = sc["station_id"]
            if len(buf) < config.ROLLING_WINDOW:
                # "New stations with <1 window of history default to 100"
                # (DESIGN_NOTES.md). Hold there and record nothing: a health value
                # derived from three readings is not a measurement, and feeding
                # it to the trend fit is worse than having no trend at all.
                continue
            if sid not in self._seeded:
                # Anchor to the first fully-informed level rather than easing
                # down to it from 100.
                #
                # Easing manufactures a decline that never happened: the glide
                # from the default 100 to the station's real level sits inside
                # the trend window for days afterwards, and the degradation
                # forecast reads it as a failing sensor. Observed on a fresh
                # database -- all eight stations reported "Degrading" with
                # maintenance dates while every one of them was fine.
                self._seeded.add(sid)
                st.health_score = round(target, 1)
            else:
                # Fall fast, recover slowly -- an intermittent sensor should not
                # look healthy again the moment it behaves for one reading.
                rate = 0.25 if target < st.health_score else 0.02
                st.health_score = round(
                    st.health_score + rate * (target - st.health_score), 1)

            ts = sc.get("timestamp")
            if isinstance(ts, datetime):
                self._health_hist.setdefault(
                    sid, deque(maxlen=config.HEALTH_HISTORY)).append(
                        (ts, st.health_score))
            self._forecast_degradation(st, ts if isinstance(ts, datetime) else None)

    # -- degradation forecast (spec objective 6) -----------------------------
    def _forecast_degradation(self, st: Station, ts: datetime | None) -> None:
        """Project the health trajectory forward to the service threshold.

        DESIGN_NOTES.md's health score is a LEVEL: it says how a station is behaving
        now. The spec separately asks the system to *predict* degradation and
        maintenance requirement, which is a question about the trajectory. A
        sensor that has fallen from 100 to 82 over two days and one that has sat
        at 82 for a month need opposite responses, and the level cannot tell
        them apart.

        A least-squares line is fitted to the trailing health history and
        extrapolated to MAINT_THRESHOLD. Three guards keep it from inventing
        precision it does not have:

        * at least HEALTH_MIN_FIT samples, so a couple of bad readings cannot
          establish a trend;
        * R^2 above HEALTH_MIN_R2, so a noisy flat line is reported as stable
          rather than as a slow decline that happens to fit;
        * never projected beyond HEALTH_MAX_HORIZON_DAYS -- a slope measured
          over hours does not support a forecast measured in months.

        This is condition-based maintenance (extrapolating a monitored condition
        indicator), not a learned time-to-failure model, and it is labelled as
        such wherever it surfaces.
        """
        hist = self._health_hist.get(st.station_id)
        if not hist or not isinstance(ts, datetime):
            return
        if len(hist) < config.HEALTH_MIN_FIT:
            st.health_trend = None
            st.degradation_state = "Stable"
            st.predicted_maintenance_at = None
            return

        t0 = hist[0][0]
        xs = [(t - t0).total_seconds() / 3600.0 for t, _ in hist]   # hours
        ys = [v for _, v in hist]
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx < 1e-9:
            return
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx   # points/hour
        intercept = my - slope * mx
        ss_tot = sum((y - my) ** 2 for y in ys)
        ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0

        per_day = slope * 24.0
        st.health_trend = round(per_day, 2)

        if st.health_score <= config.MAINT_THRESHOLD:
            # Already below the service threshold -- this is not a forecast any
            # more, it is a finding, and it should not wait on a trend fit.
            st.degradation_state = "Service due"
            st.predicted_maintenance_at = ts
            return

        declining = (-per_day) >= config.HEALTH_DEGRADE_SLOPE and r2 >= config.HEALTH_MIN_R2
        if not declining:
            st.degradation_state = "Stable"
            st.predicted_maintenance_at = None
            return

        hours = (st.health_score - config.MAINT_THRESHOLD) / (-slope)
        if hours <= 0 or hours > config.HEALTH_MAX_HORIZON_DAYS * 24:
            # Declining, but too slowly to name a date without overstating the
            # evidence. Say "degrading" and leave the date empty.
            st.degradation_state = "Degrading"
            st.predicted_maintenance_at = None
            return
        st.degradation_state = "Degrading"
        st.predicted_maintenance_at = ts + timedelta(hours=hours)

    def maintenance_report(self, db: Session) -> list[dict[str, Any]]:
        """Everything the spec's 'predict sensor degradation and maintenance
        requirements' asks for, per station, newest-first by urgency."""
        rows = []
        for st in db.scalars(select(Station)).all():
            hist = self._health_hist.get(st.station_id) or []
            rows.append({
                "station_id": st.station_id, "name": st.name,
                "health_score": st.health_score,
                "data_quality": self.data_quality(st.station_id),
                "health_trend_per_day": st.health_trend,
                "degradation_state": st.degradation_state,
                "predicted_maintenance_at": (st.predicted_maintenance_at.isoformat()
                                             if st.predicted_maintenance_at else None),
                "samples": len(hist),
                "basis": "least-squares trend on trailing health history, "
                         "extrapolated to the service threshold "
                         f"({config.MAINT_THRESHOLD:.0f}); condition-based, "
                         "not a learned failure model",
            })
        order = {"Service due": 0, "Degrading": 1, "Stable": 2}
        rows.sort(key=lambda r: (order.get(r["degradation_state"], 3),
                                 r["health_score"]))
        return rows

    def penalise_confirmed_fault(self, db: Session, station_id: str) -> None:
        st = db.get(Station, station_id)
        if st is not None:
            st.health_score = round(max(0.0, st.health_score - 25.0), 1)


# -- email -------------------------------------------------------------------
def notify(alert: Alert, station_name: str) -> None:
    """Fire-and-forget. A broken mail server must never stall the pipeline or the
    WebSocket push, so this runs on its own thread and swallows everything."""
    if alert.severity not in NOTIFY_SEVERITIES or alert.notified:
        return
    if not (config.SMTP_HOST and config.ALERT_EMAIL_TO):
        return
    alert.notified = True
    threading.Thread(target=_send, args=(alert.to_dict(), station_name), daemon=True).start()


def _send(a: dict, station_name: str) -> None:
    try:
        msg = EmailMessage()
        msg["Subject"] = f"[SkyGuard {a['severity']}] {station_name} - {a['likely_cause']}"
        msg["From"] = config.SMTP_USER
        msg["To"] = config.ALERT_EMAIL_TO
        msg.set_content(
            f"Station    : {station_name} ({a['station_id']})\n"
            f"Parameter  : {a['parameter']}\n"
            f"Observed   : {a['observed_value']}\n"
            f"Expected   : {a['expected_range']}\n"
            f"Change     : {a['change']}\n"
            f"Anomaly    : {a['anomaly_score']} ({a['severity']}, "
            f"{a['confidence']}% confidence)\n"
            f"Likely cause: {a['likely_cause']}\n\n"
            f"Evidence:\n" + "\n".join(f"  - {e}" for e in a["evidence"]) + "\n\n"
            f"Recommended: {a['recommended_action']}\n\n"
            f"Dashboard: {config.DASHBOARD_URL}/alerts/{a['alert_id']}\n")
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as s:
            s.starttls()
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASS)
            s.send_message(msg)
    except Exception as e:                      # noqa: BLE001 - never propagate
        print(f"[notify] email failed (non-fatal): {e}")


def priority(alert: Alert) -> float:
    """USP 9: confidence-aware ordering, not raw recency."""
    return (alert.confidence or 0) * SEVERITY_WEIGHT.get(alert.severity, 1)

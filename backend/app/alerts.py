"""Alert generation, de-duplication, station health, and email notification."""
from __future__ import annotations

from datetime import datetime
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

# Consecutive readings a parameter must sit below the alert threshold before its
# open alert closes itself. Hysteresis: closing on the first clean reading makes
# alerts flap on and off around the boundary, which is worse than leaving them.
CLEAR_READINGS = 5


class AlertService:
    def __init__(self) -> None:
        self._quality: dict[str, list[bool]] = {}
        self._clean: dict[tuple[str, str], int] = {}
        self._last_ts: dict[str, datetime] = {}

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
        exp_range = (f"{expected - 2:.1f}-{expected + 2:.1f}{unit}"
                     if expected is not None else None)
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
            status="open")
        db.add(alert)
        db.flush()
        return alert

    def _resolve_cleared(self, db: Session, scored: list[dict[str, Any]]) -> list[Alert]:
        """Close alerts whose condition has gone away.

        Without this an alert is immortal: it opens when a score crosses 0.40
        and only ever escalates, so on a live feed with a few percent false-alarm
        rate every station accumulates permanently-open alerts and the dashboard
        reads as though the whole network is faulty. Measured before this: 31
        open alerts across all 8 stations while all 8 were scoring Normal.

        CLAUDE.md's health section already assumes this state exists -- "recovers
        gradually after acknowledgment/resolution".
        """
        clear_keys: list[tuple[str, str]] = []
        for sc in scored:
            for param, score in (sc.get("per_param") or {}).items():
                key = (sc["station_id"], param)
                if score < config.ALERT_THRESHOLD and not sc.get("flatline"):
                    n = self._clean.get(key, 0) + 1
                    # Fire on the transition only. Appending while the counter
                    # merely SITS above the threshold ran a full alert-table
                    # query every tick -- against a database ~650ms away, that
                    # backed the write queue up until the whole app stopped
                    # answering. The counter is pinned so it cannot re-trigger.
                    if n == CLEAR_READINGS:
                        clear_keys.append(key)
                    self._clean[key] = min(n, CLEAR_READINGS)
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
        * not on schedule -- CLAUDE.md's definition is per expected reading, so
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
            quality_gap = 100.0 - self.data_quality(sc["station_id"])
            # Sustained anomaly hurts; a single spike should not gut the score.
            penalty = 0.35 * quality_gap + 6.0 * sc["final_score"]
            target = max(0.0, 100.0 - penalty)
            # Fall fast, recover slowly -- an intermittent sensor should not look
            # healthy again the moment it behaves for one reading.
            rate = 0.25 if target < st.health_score else 0.02
            st.health_score = round(st.health_score + rate * (target - st.health_score), 1)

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

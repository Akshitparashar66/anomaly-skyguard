"""Alert generation, de-duplication, station health, and email notification."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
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

        self._update_health(db, scored)
        db.commit()
        return fresh

    def _upsert_alert(self, db: Session, sc: dict[str, Any]) -> Alert | None:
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
            # Escalate in place; never silently downgrade a live alert.
            if sc["final_score"] > existing.anomaly_score:
                existing.anomaly_score = sc["final_score"]
                existing.severity = sc["severity"]
                existing.confidence = sc["confidence"]
                existing.likely_cause = sc["likely_cause"]
                # The SHAPE has to be revised too. An alert usually opens on the
                # first reading over threshold, before the fault has shown what
                # it is -- a drift looks like a spike until it keeps climbing,
                # and a freeze is not visible until enough identical readings
                # accumulate. Freezing alert_type at creation time pins the
                # Override dropdown to whatever the noise looked like.
                existing.alert_type = sc.get("alert_type", existing.alert_type)
                existing.recommended_action = RECOMMENDED.get(
                    sc["likely_cause"], existing.recommended_action)
                existing.evidence = sc["evidence"]
                existing.observed_value = obs
                existing.change = change
                existing.timestamp = sc["timestamp"]
                return existing
            return None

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

    # -- data quality + health (USP 7) --------------------------------------
    def _record_quality(self, sc: dict[str, Any]) -> None:
        """data_quality = valid readings / expected readings, computed live."""
        ok = not sc["problems"]
        buf = self._quality.setdefault(sc["station_id"], [])
        buf.append(ok)
        del buf[:-100]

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

"""FastAPI surface. Endpoint set matches the API block in DESIGN_NOTES.md."""
from __future__ import annotations

import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import (BackgroundTasks, Depends, FastAPI, HTTPException, Query,
                     WebSocket, WebSocketDisconnect)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from . import config
from .alerts import NON_FAULT_CAUSES, priority
from .db import SessionLocal, init_db
from .faults import ALL_KINDS
from .models import Alert, AnomalyScore, Reading, Station
from .pipeline import pipeline
from .ws import manager


def get_db():
    with SessionLocal() as db:
        yield db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    await pipeline.start()
    yield
    await pipeline.stop()


app = FastAPI(title="SkyGuard AI", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"],
                   allow_headers=["*"])


# --- schemas ----------------------------------------------------------------
class InjectRequest(BaseModel):
    kind: str = Field(..., description=f"one of {sorted(ALL_KINDS)}")
    station_id: str | None = None
    param: str = "temp"
    magnitude: float | None = None
    duration_ticks: int | None = None
    cluster: str | None = Field(None, description="regional-event only: NW or WC")


class OverrideRequest(BaseModel):
    reason: str


class IngestReading(BaseModel):
    """One reading pushed in from real hardware (see edge/skyguard_edge.ino).

    The three parameters SIH26073 names are the whole payload -- exactly what a
    BME280, or a BMP280 paired with a DHT11, reports on an ESP32 node. Rainfall
    is accepted from a node that has a gauge but is stored rather than scored.
    """
    station_id: str
    timestamp: datetime | None = None
    temp: float | None = None
    humidity: float | None = None
    pressure: float | None = None
    rainfall: float | None = None
    # What the node's own on-device triage concluded. Recorded for comparison,
    # never trusted: the server re-derives every score from the raw reading, so a
    # compromised or miscalibrated node cannot talk its way out of an alert.
    edge_score: float | None = None
    edge_reason: str | None = None


class IngestBatch(BaseModel):
    readings: list[IngestReading]


# --- health / meta ----------------------------------------------------------
@app.get("/health")
def health() -> dict[str, Any]:
    eng = pipeline.engine
    return {"status": "ok", "scoring_enabled": eng.ready,
            "source": type(pipeline.source).__name__, "ticks": pipeline.tick_count,
            "active_faults": len(pipeline.injector.active()),
            # Whether a severity band still means what it claims. Uncalibrated,
            # the engine compares a worst-of-four statistic against cutoffs
            # measured for a single channel and over-reports about fivefold, so
            # this is not cosmetic -- it says whether to trust the badges.
            "calibration": {
                "bootstrapped": bool(eng.calibration.get("magnitude_knots")),
                "window": eng.calibration.get("window"),
                "adapted_to_live_data": eng.adapted,
                "samples": len(eng._obs),
            },
            # SIH26073 specifies detection "using only" temperature, pressure and
            # humidity. `scored` and `cross_sensor_predictors` are read off the
            # loaded models, so they are the ground truth rather than a claim.
            "parameters": {
                "stored": list(config.PARAMS),
                "scored": list(config.MODELED),
                "cross_sensor_predictors": (eng.models.get("cross_cols", {}) or {}).get("temp"),
            },
            # Worth watching on demo day: sockets accumulate on every page
            # reload, and a stuck one used to stall the whole pipeline.
            "live_clients": len(manager.active)}


# --- stations ---------------------------------------------------------------
@app.get("/stations")
def list_stations(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    live = {s["station_id"]: s for s in
            (pipeline.last_tick and [__slim(x) for x in pipeline.last_tick] or [])}
    out = []
    for st in db.scalars(select(Station)).all():
        cur = live.get(st.station_id, {})
        out.append({
            "station_id": st.station_id, "name": st.name, "lat": st.lat, "lng": st.lng,
            "cluster_id": st.cluster_id, "health_score": st.health_score,
            "data_quality": pipeline.alerts.data_quality(st.station_id),
            # Where the station is heading, not just where it is (objective 6).
            "health_trend": st.health_trend,
            "degradation_state": st.degradation_state,
            "predicted_maintenance_at": (st.predicted_maintenance_at.isoformat()
                                         if st.predicted_maintenance_at else None),
            "neighbors": config.NEIGHBORS[st.station_id],
            "severity": cur.get("severity", "Normal"),
            "warming_up": bool(cur.get("warming_up")),
            "final_score": cur.get("final_score", 0.0),
            "likely_cause": cur.get("likely_cause", "NORMAL"),
            "latest": cur.get("reading", {}),
        })
    return out


@app.get("/maintenance")
def maintenance(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Predicted sensor degradation and maintenance requirement, per station.

    Ordered by urgency (service due, then degrading, then stable), so the top of
    the list is the dispatch queue.
    """
    return pipeline.alerts.maintenance_report(db)


def __slim(s: dict) -> dict:
    from .pipeline import _slim
    return _slim(s)


@app.get("/stations/{station_id}/readings")
def station_readings(station_id: str, limit: int = Query(200, le=2000),
                     db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    if station_id not in config.STATIONS:
        raise HTTPException(404, f"unknown station {station_id}")
    # "Most recent" means most recently OBSERVED, which is insertion order, not
    # the largest timestamp. Under replay the timestamp is a simulated clock that
    # jumps backwards every time the tape loops to the start of its window, so
    # ordering by it pins the chart to whatever the end of the window read and
    # the trace stops tracking the live feed entirely. Changing REPLAY_START
    # makes that immediate rather than gradual: readings stored under the
    # previous window outrank every new one.
    rows = db.scalars(
        select(Reading).where(Reading.station_id == station_id)
        .order_by(Reading.reading_id.desc()).limit(limit)).all()
    scores = {s.reading_id: s for s in db.scalars(
        select(AnomalyScore).where(
            AnomalyScore.reading_id.in_([r.reading_id for r in rows]))).all()}
    out = []
    for r in reversed(rows):
        sc = scores.get(r.reading_id)
        out.append({
            "reading_id": r.reading_id, "timestamp": r.timestamp.isoformat(),
            **{p: getattr(r, p) for p in config.PARAMS},
            "final_score": sc.final_score if sc else None,
            "severity": sc.severity_band if sc else None,
        })
    return out


@app.get("/stations/{station_id}/corrected")
def station_corrected(station_id: str, limit: int = Query(200, le=2000),
                      db: Session = Depends(get_db)) -> dict[str, Any]:
    """The station's series with modelled replacements for the readings its own
    verdict says are wrong -- the spec's optional "corrected data estimation".

    The raw observation is always returned alongside, and is never overwritten in
    storage. Only readings whose verdict implicates the SENSOR are substituted; a
    reading attributed to genuine weather is passed through untouched, because
    correcting it would erase the observation the network exists to capture.
    """
    if station_id not in config.STATIONS:
        raise HTTPException(404, f"unknown station {station_id}")
    rows = db.scalars(
        select(Reading).where(Reading.station_id == station_id)
        .order_by(Reading.reading_id.desc()).limit(limit)).all()
    if not rows:
        return {"station_id": station_id, "series": [], "substituted": 0}
    # Taken from the timestamps themselves rather than from the ends of the list.
    # Insertion order is not time order once the replay loops back to the start
    # of its window, and a reversed BETWEEN silently matches no alerts at all.
    stamps = [r.timestamp for r in rows]
    window = (min(stamps), max(stamps))
    fixes = {(a.parameter, a.timestamp): a for a in db.scalars(
        select(Alert).where(Alert.station_id == station_id,
                            Alert.corrected_value.is_not(None),
                            Alert.timestamp >= window[0],
                            Alert.timestamp <= window[1])).all()}
    series, n = [], 0
    for r in reversed(rows):
        rec = {"timestamp": r.timestamp.isoformat()}
        for prm in config.PARAMS:
            raw = getattr(r, prm)
            fix = fixes.get((prm, r.timestamp))
            rec[prm] = raw
            if fix is not None:
                rec[f"{prm}_corrected"] = fix.corrected_value
                rec[f"{prm}_correction_method"] = fix.correction_method
                n += 1
        series.append(rec)
    return {"station_id": station_id, "series": series, "substituted": n,
            "policy": "advisory only; raw observations are never overwritten, and "
                      "readings attributed to genuine weather are not substituted"}


# --- alerts -----------------------------------------------------------------
def _alert_rows(db: Session, severity: str | None, station_id: str | None,
                status: str | None, since: str | None, limit: int) -> list[Alert]:
    q = select(Alert)
    if severity:
        q = q.where(Alert.severity == severity)
    if station_id:
        q = q.where(Alert.station_id == station_id)
    if status:
        q = q.where(Alert.status == status)
    if since:
        try:
            q = q.where(Alert.timestamp >= datetime.fromisoformat(since))
        except ValueError:
            raise HTTPException(400, "since must be ISO-8601")
    # The LIMIT decides what the page can contain, so the "live first" rule has
    # to be applied in SQL and not only in the sort below. Two things defeated it
    # here. Ordering by Alert.timestamp is ordering by the SIMULATED clock, which
    # jumps backwards whenever the replay loops or REPLAY_START moves -- alerts
    # stamped under a previous window outrank every new one and fill the page.
    # And even on a monotonic clock, a long backlog of resolved rows would push
    # the live ones past the limit. Either way the Reports table came back
    # entirely closed, with "closed" in place of every Acknowledge/Override
    # button, which reads as the page being broken rather than as the query
    # having discarded the actionable rows before Python ever saw them.
    live = case((Alert.status.in_(("open", "acknowledged")), 1), else_=0)
    rows = db.scalars(
        q.order_by(live.desc(), Alert.alert_id.desc()).limit(limit)).all()
    # USP 9: confidence x severity, not recency. Live alerts always outrank
    # closed ones -- a resolved Critical must not bury an actionable High.
    return sorted(rows,
                  key=lambda a: (a.status in ("open", "acknowledged"), priority(a)),
                  reverse=True)


@app.get("/alerts")
def list_alerts(severity: str | None = None, station: str | None = None,
                status: str | None = None, since: str | None = None,
                limit: int = Query(200, le=2000),
                db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    out = []
    for a in _alert_rows(db, severity, station, status, since, limit):
        d = a.to_dict()
        d["station_name"] = config.STATIONS[a.station_id][0]
        d["priority"] = round(priority(a), 1)
        d["is_sensor_fault"] = a.likely_cause not in NON_FAULT_CAUSES
        d["alert_type"] = a.alert_type
        out.append(d)
    return out


@app.get("/alerts/export")
def export_alerts(severity: str | None = None, station: str | None = None,
                  status: str | None = None, since: str | None = None,
                  db: Session = Depends(get_db)) -> StreamingResponse:
    rows = _alert_rows(db, severity, station, status, since, 10000)
    buf = io.StringIO()
    cols = ["alert_id", "timestamp", "station_id", "station_name", "severity",
            "alert_type", "parameter", "observed_value", "expected_range", "change",
            "anomaly_score", "confidence", "likely_cause", "recommended_action",
            "status", "training_signal", "corrected_value", "correction_method",
            "top_channel", "top_channel_share", "evidence"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for a in rows:
        d = a.to_dict()
        d["station_name"] = config.STATIONS[a.station_id][0]
        d["evidence"] = " | ".join(d.get("evidence") or [])
        top = (d.get("contributions") or [{}])[0]
        d["top_channel"] = top.get("channel")
        d["top_channel_share"] = top.get("share")
        w.writerow(d)
    buf.seek(0)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="skyguard-alerts-{stamp}.csv"'})


def _push_alert(bg: BackgroundTasks, a: Alert) -> None:
    """Republish an alert the operator just acted on.

    The dashboard's live panel is fed ONLY by the socket, and it shows the rows
    whose status is still "open". Its client-side merge already treats a repeat
    alert_id as an update rather than a duplicate, so one push is enough to make
    an acknowledged row leave the panel.

    Nothing else republishes after an operator acts. Auto-resolution rides along
    on the tick broadcast because persist_tick folds cleared alerts into the same
    list; acknowledge and override just commit and return. Without this the panel
    keeps serving a stale "open" copy until the page is reloaded, which reads as
    the button having done nothing.

    Sent as a background task deliberately: the DB work above runs in the
    threadpool, and awaiting a fan-out to a half-open socket on the event loop
    would stall the pipeline's own tick (see ws.py).
    """
    d = a.to_dict()
    d["station_name"] = config.STATIONS[a.station_id][0]
    bg.add_task(manager.broadcast,
                {"type": "alerts", "alerts": [d],
                 "faults": pipeline.injector.active()})


@app.post("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: int, bg: BackgroundTasks,
                db: Session = Depends(get_db)) -> dict[str, Any]:
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "alert not found")
    a.acknowledged = True
    if a.status == "open":
        a.status = "acknowledged"
    db.commit()
    _push_alert(bg, a)
    return a.to_dict()


# Reason vocabulary is type-aware: a spike and a stuck sensor call for different
# operator judgements, and offering the wrong list produces a useless signal.
OVERRIDE_REASONS = {
    "event": ["Not an anomaly – genuine event", "Correctly flagged"],
    "fault": ["Confirmed sensor fault", "Known issue – already ticketed",
              "Incorrect severity"],
}
# Keyed on the anomaly SHAPE (Alert.alert_type), not the RCA verdict. A spike
# might be a real gust; a stuck sensor never is, so offering "genuine event"
# there would collect a meaningless training signal.
EVENT_SHAPED = {"Spike", "Regional-event"}


def _reason_set(alert: Alert) -> str:
    return "event" if (alert.alert_type or "") in EVENT_SHAPED else "fault"


def _normalise(reason: str) -> str:
    """Accept a plain hyphen for the en-dash in DESIGN_NOTES.md's reason strings."""
    return reason.replace("–", "-").strip()


@app.get("/alerts/{alert_id}/override-options")
def override_options(alert_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "alert not found")
    kind = _reason_set(a)
    return {"alert_id": alert_id, "kind": kind, "alert_type": a.alert_type,
            "reasons": OVERRIDE_REASONS[kind]}


@app.post("/alerts/{alert_id}/override")
def override(alert_id: int, body: OverrideRequest, bg: BackgroundTasks,
             db: Session = Depends(get_db)) -> dict[str, Any]:
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "alert not found")
    allowed = OVERRIDE_REASONS[_reason_set(a)]
    match = next((r for r in allowed if _normalise(r) == _normalise(body.reason)), None)
    if match is None:
        raise HTTPException(400, {"error": "reason not valid for this alert type",
                                  "alert_type": a.alert_type, "allowed": allowed})
    # The record is never deleted -- status becomes "overridden" and the reason
    # is kept as a training signal.
    a.status = "overridden"
    a.training_signal = match
    if match == "Confirmed sensor fault":
        pipeline.alerts.penalise_confirmed_fault(db, a.station_id)
    db.commit()
    _push_alert(bg, a)
    return a.to_dict()


# --- simulator (demo control) ----------------------------------------------
@app.post("/ingest")
async def ingest(body: IngestBatch) -> dict[str, Any]:
    """Accept readings from real stations (SOURCE=ingest).

    The readings go through the identical path a replayed tick takes -- fault
    injector, validation, scoring, RCA, alerting, WebSocket -- so hardware and
    demo exercise one implementation rather than two.

    The node's own `edge_score` is stored as context and never substituted for
    the server's: on-device triage decides when to spend radio power, not
    whether an alert is warranted. A node whose sensor has failed is in no
    position to grade itself.
    """
    if not body.readings:
        raise HTTPException(400, "no readings supplied")
    unknown = sorted({r.station_id for r in body.readings} - set(config.STATIONS))
    if unknown:
        raise HTTPException(404, f"unknown station(s): {', '.join(unknown)}")

    now = datetime.now(timezone.utc)
    batch = []
    for r in body.readings:
        d = r.model_dump()
        d.pop("edge_score", None)
        d.pop("edge_reason", None)
        d["timestamp"] = r.timestamp or now
        batch.append(d)
    payload = await pipeline.ingest(batch)
    return {"accepted": len(batch), "tick": payload["tick"],
            "stations": [{"station_id": s["station_id"], "severity": s["severity"],
                          "final_score": s["final_score"],
                          "likely_cause": s["likely_cause"]}
                         for s in payload["stations"]]}


@app.post("/simulator/inject")
def inject(body: InjectRequest) -> dict[str, Any]:
    if body.kind != "regional-event" and not body.station_id:
        raise HTTPException(400, "station_id is required for sensor faults")
    try:
        return pipeline.inject(kind=body.kind, station_id=body.station_id,
                               param=body.param, magnitude=body.magnitude,
                               duration_ticks=body.duration_ticks,
                               cluster=body.cluster)
    except (ValueError, NotImplementedError) as e:
        raise HTTPException(400, str(e))


@app.get("/simulator/faults")
def active_faults() -> dict[str, Any]:
    return {"faults": pipeline.injector.active(),
            "kinds": sorted(ALL_KINDS),
            "clusters": {k: v for k, v in config.CLUSTERS.items()}}


@app.delete("/simulator/faults/{fault_id}")
def clear_fault(fault_id: str) -> dict[str, Any]:
    if not pipeline.injector.clear(fault_id):
        raise HTTPException(404, "no such fault")
    return {"cleared": fault_id}


@app.post("/simulator/reset")
def reset() -> dict[str, Any]:
    return pipeline.reset()


# --- live -------------------------------------------------------------------
@app.websocket("/live")
async def live(ws: WebSocket) -> None:
    await manager.connect(ws)
    try:
        if pipeline.last_tick:
            from .pipeline import _slim
            await ws.send_json({"type": "snapshot",
                                "stations": [_slim(s) for s in pipeline.last_tick],
                                "faults": pipeline.injector.active()})
        while True:
            await ws.receive_text()      # client keepalive; payloads ignored
    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception:                    # noqa: BLE001
        manager.disconnect(ws)

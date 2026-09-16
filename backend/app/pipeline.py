"""The live loop: source -> injector -> validate -> score -> alert -> broadcast.

The ordering here is the whole architecture. Faults are applied immediately
after the source and before anything that reasons about the data, so every stage
downstream -- validation, scoring, RCA -- sees an ordinary reading and has no way
to know an injection happened. That is what makes a dashboard demo honest: the
judges watch the real detector work, not a scripted animation.
"""
from __future__ import annotations

import asyncio
import traceback
from datetime import datetime, timezone
from typing import Any

from . import config
from .alerts import AlertService, notify
from .db import SessionLocal
from .engine import DetectionEngine
from .faults import FaultInjector
from .sources import build_source
from .ws import manager

# Ticks allowed to queue for writing before the oldest are discarded.
MAX_PENDING_TICKS = 40


class Pipeline:
    def __init__(self) -> None:
        self.source = build_source()
        self.injector = FaultInjector()
        self.engine = DetectionEngine()
        self.alerts = AlertService()
        self.running = False
        self.tick_count = 0
        self.last_tick: list[dict[str, Any]] = []
        self._task: asyncio.Task | None = None
        self._queue: asyncio.Queue = asyncio.Queue()
        self._writer: asyncio.Task | None = None

    # -- lifecycle -----------------------------------------------------------
    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self.running = True
        self._task = asyncio.create_task(self._run())
        self._writer = asyncio.create_task(self._persist_worker())

    async def stop(self) -> None:
        self.running = False
        for t in (self._task, self._writer):
            if t:
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass

    async def _run(self) -> None:
        while self.running:
            try:
                # With SOURCE=ingest there is no tape to advance: real stations
                # push their own readings and set their own cadence. The loop
                # still runs so the writer and the WebSocket stay live.
                if config.SOURCE.lower() != "ingest":
                    await self.tick()
            except Exception:                    # noqa: BLE001
                # One bad tick must not kill the demo. Log and keep going.
                traceback.print_exc()
            await asyncio.sleep(config.TICK_SECONDS)

    async def ingest(self, readings: list[dict[str, Any]]) -> dict[str, Any]:
        """Score and store a batch of readings pushed in from real hardware.

        The same path a replayed tick takes -- injector, scoring, RCA, alerting,
        broadcast -- so a field deployment and the demo exercise one code path
        rather than two. The injector stays in the chain deliberately: the
        Simulator page must still be able to break a real station's feed on
        demand without the detector being told.
        """
        out, dropped = [], []
        for r in readings:
            got = self.injector.apply(r)
            if got is None:
                dropped.append(r["station_id"])       # comm-failure / missing
            else:
                out.append(got)

        scored = self.engine.score_tick(out) if out else []
        tick_ts = next((r.get("timestamp") for r in readings if r.get("timestamp")),
                       datetime.now(timezone.utc))
        for sid in dropped:
            scored.append(self._comm_failure(sid, tick_ts))

        self.tick_count += 1
        self.last_tick = scored
        payload = {"type": "tick", "tick": self.tick_count,
                   "timestamp": _ts(scored), "stations": [_slim(s) for s in scored],
                   "alerts": [], "faults": self.injector.active()}
        await manager.broadcast(payload)
        self._queue.put_nowait(scored)
        return payload

    # -- one tick ------------------------------------------------------------
    async def tick(self) -> dict[str, Any]:
        raw = self.source.tick()

        # A source that has jumped in time hands back readings that are not the
        # successors of the last ones. Rolling windows spanning that seam score
        # it as a network-wide anomaly, so the state goes rather than the seam
        # being explained away afterwards.
        if getattr(self.source, "discontinuity", False):
            self.engine.reset_history()
            self.alerts.reset_schedule()
            print("[pipeline] source discontinuity; rolling windows reset")

        # 1. inject BEFORE anything inspects the data
        readings, dropped = [], []
        for r in raw:
            out = self.injector.apply(r)
            if out is None:
                dropped.append(r["station_id"])   # comm-failure / missing
            else:
                readings.append(out)

        # 2. score the surviving readings
        scored = self.engine.score_tick(readings) if readings else []

        # 3. a station that went quiet is RCA rule 5, decided without scoring.
        # It is stamped with the tick's own time, not the wall clock: under
        # replay those differ by months, and a pseudo-reading carrying real
        # "now" lands outside every time-range query the dashboard makes and
        # breaks the schedule arithmetic behind data_quality.
        tick_ts = next((r["timestamp"] for r in raw if r.get("timestamp")),
                       datetime.now(timezone.utc))
        for sid in dropped:
            scored.append(self._comm_failure(sid, tick_ts))

        # 4. push to the dashboard BEFORE persisting.
        #
        # A hosted database sits ~650ms away and a tick makes several round
        # trips, so waiting for the write before broadcasting put the database's
        # latency directly into the dashboard's frame rate -- measured at one
        # tick per 20 seconds against Supabase. The live view is derived
        # entirely from data already in memory, so it does not need the write to
        # have landed. Persistence is durability, not display.
        self.tick_count += 1
        self.last_tick = scored
        payload = {"type": "tick", "tick": self.tick_count,
                   "timestamp": _ts(scored), "stations": [_slim(s) for s in scored],
                   "alerts": [], "faults": self.injector.active()}
        await manager.broadcast(payload)

        # 5. persist off the critical path. Alerts raised by the write are
        #    broadcast separately when they land; the client merges by id.
        self._queue.put_nowait(scored)
        return payload

    async def _persist_worker(self) -> None:
        """Drains the write queue. One tick's writes at a time, so a slow
        database falls behind rather than corrupting ordering."""
        loop = asyncio.get_running_loop()
        while True:
            scored = await self._queue.get()
            try:
                # Under a sustained backlog, drop the oldest rather than grow
                # without bound -- a demo would rather lose history than stall.
                if self._queue.qsize() > MAX_PENDING_TICKS:
                    dropped = 0
                    while self._queue.qsize() > MAX_PENDING_TICKS // 2:
                        self._queue.get_nowait()
                        self._queue.task_done()
                        dropped += 1
                    print(f"[pipeline] write queue backlogged; dropped {dropped} ticks")
                fresh = await loop.run_in_executor(None, self._persist, scored)
                if fresh:
                    await manager.broadcast(
                        {"type": "alerts", "alerts": fresh,
                         "faults": self.injector.active()})
            except Exception:                # noqa: BLE001
                traceback.print_exc()
            finally:
                self._queue.task_done()

    def _persist(self, scored: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            created = self.alerts.persist_tick(db, scored)
            out = []
            for a in created:
                name = config.STATIONS[a.station_id][0]
                notify(a, name)
                d = a.to_dict()
                d["station_name"] = name
                out.append(d)
            db.commit()
            return out

    def _comm_failure(self, station_id: str, ts: datetime | None = None) -> dict[str, Any]:
        # The station sent nothing, so there is a hole in the archive at a known
        # timestamp. Its neighbours did report, and they are the best evidence
        # available for what should have been there.
        correction = self.engine.impute(station_id, "temp", ts)
        evidence = [f"no reading received from {config.STATIONS[station_id][0]} "
                    f"within the expected interval",
                    "station stopped transmitting; sensor health unknown"]
        if correction:
            band = (f" +/-{correction['uncertainty']:.1f}{correction['unit']}"
                    if correction.get("uncertainty") else "")
            evidence.append(f"estimated temp for the missing slot "
                            f"{correction['value']:.1f}{correction['unit']}{band} "
                            f"({correction['method']}: {correction['basis']})")
        return {
            "station_id": station_id, "timestamp": ts or datetime.now(timezone.utc),
            "reading": {"station_id": station_id}, "problems": ["all:no-data"],
            "isolated": not config.NEIGHBORS[station_id], "parameter": "temp",
            "temporal_score": 0.0, "spatial_score": 0.5, "cross_sensor_score": 0.0,
            "final_score": 0.90, "severity": "High", "confidence": 85.0,
            "likely_cause": "COMMUNICATION FAILURE", "alert_type": "Comm-failure",
            "warming_up": False,
            "flatline": False,
            "expected": None,
            # Every channel is pinned for a station that sent nothing, so there
            # is no attribution to make -- reporting weights over pinned values
            # would dress up a structural verdict as a measured one.
            "contributions": [],
            "correction": correction,
            "evidence": evidence,
        }

    # -- dashboard actions ---------------------------------------------------
    def inject(self, kind: str, station_id: str | None = None, param: str = "temp",
               magnitude: float | None = None, duration_ticks: int | None = None,
               cluster: str | None = None) -> dict[str, Any]:
        """Everything the Simulator page can trigger."""
        if kind == "regional-event":
            cluster = cluster or (config.STATIONS[station_id][3] if station_id else "NW")
            if not hasattr(self.source, "trigger_regional"):
                raise ValueError("this source cannot stage a regional event")
            info = self.source.trigger_regional(cluster, ticks=duration_ticks or 12)
            return {"kind": kind, **info}
        f = self.injector.add(kind, station_id, param, magnitude, duration_ticks)
        return f.to_dict()

    def reset(self) -> dict[str, Any]:
        n = self.injector.reset()
        if hasattr(self.source, "clear_regional"):
            self.source.clear_regional()
        return {"cleared": n}


def _ts(scored: list[dict[str, Any]]) -> str | None:
    for s in scored:
        t = s.get("timestamp")
        if isinstance(t, datetime):
            return t.isoformat()
    return None


def _slim(s: dict[str, Any]) -> dict[str, Any]:
    """What the map and station cards need -- not the whole scoring payload."""
    r = s.get("reading", {})
    return {
        "station_id": s["station_id"], "name": config.STATIONS[s["station_id"]][0],
        "lat": config.STATIONS[s["station_id"]][1],
        "lng": config.STATIONS[s["station_id"]][2],
        "severity": s["severity"], "final_score": s["final_score"],
        "warming_up": bool(s.get("warming_up")),
        "confidence": s["confidence"], "likely_cause": s["likely_cause"],
        "parameter": s["parameter"],
        "temporal_score": s["temporal_score"], "spatial_score": s["spatial_score"],
        "cross_sensor_score": s["cross_sensor_score"],
        "evidence": s.get("evidence", []),
        # Exact per-channel attribution and the modelled replacement value. Both
        # are small and already computed; sending them with the tick means the
        # dashboard can explain a verdict without a second round trip.
        "contributions": s.get("contributions", []),
        "correction": s.get("correction"),
        "reading": {p: r.get(p) for p in config.PARAMS},
    }


pipeline = Pipeline()

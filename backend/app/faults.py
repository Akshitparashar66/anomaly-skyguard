"""Fault injection as a pipeline layer, not a data source.

This sits between whatever is producing readings (real ERA5 replay, a live API,
or the procedural simulator) and the detection engine. Because it mutates
readings in flight, the system can run on genuine observational data and still
break a sensor on demand from the dashboard -- which is the whole point: the
detector has no idea an injection happened, so what the judges watch is the real
detector reacting to a real-looking failure.

Two families, and the difference matters:

* SENSOR faults mutate one station's one parameter. The reading becomes
  physically dishonest -- temperature moves while humidity and pressure do not --
  and that inconsistency is exactly what the cross-sensor channel detects.

* REGIONAL_EVENT is NOT synthesized here. Fabricating one by adding a constant
  to temperature produces a physically impossible reading, which the detector
  correctly reports as a sensor fault (measured: cross-sensor 1.00). A real
  weather front moves every sensor at every station coherently. So the replay
  source handles it by jumping the whole cluster's cursor to a genuine
  historical extreme window -- see sources.ReplaySource.trigger_regional.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import itertools
import uuid

from . import config

SENSOR_KINDS = {"spike", "drift", "stuck", "corruption", "comm-failure", "missing"}
ALL_KINDS = SENSOR_KINDS | {"regional-event"}

_ids = itertools.count(1)


@dataclass
class Fault:
    """One active injection. `magnitude` is in the parameter's own units."""
    kind: str
    station_id: str
    param: str = "temp"
    magnitude: float = 12.0
    duration_ticks: int | None = None      # None = until cleared from the dashboard
    fault_id: str = field(default_factory=lambda: f"f{next(_ids)}-{uuid.uuid4().hex[:4]}")
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    ticks: int = 0
    _held: float | None = None             # stuck: the value being repeated
    _drift: float = 0.0                    # drift: accumulated offset

    @property
    def expired(self) -> bool:
        return self.duration_ticks is not None and self.ticks >= self.duration_ticks

    def to_dict(self) -> dict[str, Any]:
        return {"fault_id": self.fault_id, "kind": self.kind,
                "station_id": self.station_id, "param": self.param,
                "magnitude": self.magnitude, "ticks": self.ticks,
                "duration_ticks": self.duration_ticks,
                "created_at": self.created_at.isoformat()}


class FaultInjector:
    """Holds the active faults and applies them to each reading passing through.

    A reading is a plain dict: {station_id, timestamp, temp, humidity, ...}.
    Returning None means the reading never arrives -- that is how comm-failure
    and missing-data are represented, and the ingestion layer raises
    COMMUNICATION FAILURE on its own when a station goes quiet.
    """

    def __init__(self) -> None:
        self._faults: dict[str, Fault] = {}

    # -- dashboard-facing ----------------------------------------------------
    def add(self, kind: str, station_id: str, param: str = "temp",
            magnitude: float | None = None, duration_ticks: int | None = None) -> Fault:
        if kind not in ALL_KINDS:
            raise ValueError(f"unknown fault kind {kind!r}; expected one of {sorted(ALL_KINDS)}")
        if station_id not in config.STATIONS:
            raise ValueError(f"unknown station {station_id!r}")
        if param not in config.PARAMS:
            raise ValueError(f"unknown parameter {param!r}")
        if magnitude is None:
            magnitude = _DEFAULT_MAGNITUDE.get(kind, {}).get(param, 12.0)
        f = Fault(kind=kind, station_id=station_id, param=param,
                  magnitude=float(magnitude), duration_ticks=duration_ticks)
        self._faults[f.fault_id] = f
        return f

    def clear(self, fault_id: str) -> bool:
        return self._faults.pop(fault_id, None) is not None

    def reset(self) -> int:
        n = len(self._faults)
        self._faults.clear()
        return n

    def active(self) -> list[dict[str, Any]]:
        return [f.to_dict() for f in self._faults.values()]

    def active_for(self, station_id: str) -> list[Fault]:
        return [f for f in self._faults.values() if f.station_id == station_id]

    # -- pipeline-facing -----------------------------------------------------
    def apply(self, reading: dict[str, Any]) -> dict[str, Any] | None:
        """Mutate one reading. None = the reading is dropped (never transmitted)."""
        faults = self.active_for(reading["station_id"])
        if not faults:
            return reading

        out = dict(reading)
        for f in faults:
            if f.expired:
                continue
            f.ticks += 1
            out = self._apply_one(f, out)
            if out is None:
                self._reap()
                return None
        self._reap()
        return out

    def _apply_one(self, f: Fault, r: dict[str, Any]) -> dict[str, Any] | None:
        p, lo, hi = f.param, *config.PHYS.get(f.param, (-1e9, 1e9))
        val = r.get(p)

        if f.kind in ("comm-failure", "missing"):
            return None

        if val is None:
            return r

        if f.kind == "spike":
            # one-off jolt: only the first tick is displaced
            r[p] = val + f.magnitude if f.ticks == 1 else val

        elif f.kind == "drift":
            # slow ramp -- the hard case, invisible per-reading, obvious over hours
            f._drift += f.magnitude
            r[p] = val + f._drift

        elif f.kind == "stuck":
            if f._held is None:
                f._held = val
            r[p] = f._held

        elif f.kind == "corruption":
            # outside the physical range entirely; validation catches this one
            r[p] = hi + abs(f.magnitude) * 10

        # keep every fault except corruption inside the physical envelope, so the
        # detector has to reason about it rather than range-checking it away
        if f.kind != "corruption":
            r[p] = max(lo, min(hi, r[p]))
        r["_injected"] = True
        return r

    def _reap(self) -> None:
        for fid in [k for k, f in self._faults.items() if f.expired]:
            del self._faults[fid]


# Defaults chosen to land clearly inside a severity band rather than on a
# boundary -- a demo injection that scores 0.41 reads as noise to a judge.
_DEFAULT_MAGNITUDE = {
    "spike":      {"temp": 12.0, "humidity": 35.0, "pressure": 25.0, "wind_speed": 45.0},
    "drift":      {"temp": 0.8, "humidity": 2.5, "pressure": 1.5, "wind_speed": 2.0},
    "stuck":      {"temp": 0.0, "humidity": 0.0, "pressure": 0.0, "wind_speed": 0.0},
    "corruption": {"temp": 50.0, "humidity": 50.0, "pressure": 50.0, "wind_speed": 50.0},
}

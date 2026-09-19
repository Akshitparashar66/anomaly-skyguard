"""Pluggable reading sources. Each yields one *tick* -- all 8 stations at a
single timestamp -- because the spatial channel needs neighbour values aligned
on the same instant.

ReplaySource is the one to demo on: real ERA5 observations played back fast
enough to look live. The correlations, diurnal cycles and genuine regional
fronts are all real, so "is the sensor failing or the atmosphere changing" is a
question being asked of real weather rather than of a random walk.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
import json
import random

from . import config


class ReplaySource:
    """Accelerated playback of the real ERA5 history in skyguard_raw.csv."""

    def __init__(self, csv_path: Path | None = None, start: str = "") -> None:
        import pandas as pd

        csv_path = Path(csv_path or config.REPLAY_CSV)
        if not csv_path.exists():
            raise FileNotFoundError(
                f"{csv_path} not found. Download skyguard_raw.csv from the Colab run "
                f"(sections 1-2 of ml/train_skyguard.ipynb) into backend/app/data/."
            )
        # The archive still carries the wind columns it was downloaded with; they
        # are never loaded, so nothing downstream can come to depend on them.
        df = pd.read_csv(csv_path, parse_dates=["timestamp"],
                         usecols=["timestamp", "station_id", *config.PARAMS])
        df = df[df.station_id.isin(config.STATIONS)]
        # Exactly the cleaning the notebook applies before fitting. Replaying
        # rows the models were never shown in this form is a train/serve skew:
        # a physically impossible value left in the archive surfaces as a DATA
        # CORRUPTION verdict that no sensor caused, and a one-hour gap left as
        # NaN shortens the rolling window the temporal knots were measured on.
        # Injected corruption still reaches the detector -- the injector runs
        # after this, which is the whole point of keeping it a separate layer.
        for p, (lo, hi) in config.PHYS.items():
            if p in df.columns:
                df.loc[~df[p].between(lo, hi), p] = float("nan")
        df = df.drop_duplicates(["station_id", "timestamp"]).sort_values("timestamp")
        self._wide = {p: df.pivot(index="timestamp", columns="station_id", values=p)
                            .interpolate(limit=3)
                      for p in config.PARAMS}
        self.index = self._wide["temp"].index
        start_ts = (pd.Timestamp(start) if start
                    else self.index.max() - pd.Timedelta(days=30))
        self.cursor = int(self.index.searchsorted(start_ts))
        self.start_cursor = self.cursor
        # The window is bounded rather than running to the end of the archive.
        # Left open-ended it walks out of the season it started in -- one hour of
        # weather per TICK_SECONDS means a September start is showing December
        # inside an hour, and the temperatures on the map stop matching the
        # stations they are labelled with. A window at least one rolling window
        # long, so the seam is never inside the history the temporal channel
        # needs.
        span = max(int(config.REPLAY_DAYS * 24), config.ROLLING_WINDOW + 1)
        self.end_cursor = min(len(self.index) - 1, self.start_cursor + span)
        # Set for one tick after the tape loops, so the pipeline can drop the
        # rolling windows instead of scoring across the seam. See tick().
        self.discontinuity = False
        # per-station cursor offset, so one cluster can be jumped independently
        self.offset: dict[str, int] = {s: 0 for s in config.STATIONS}
        self._regional_left = 0
        self._regional_cluster: str | None = None

    # -- regional event: real weather, not arithmetic ------------------------
    def trigger_regional(self, cluster: str, ticks: int = 12) -> dict[str, Any]:
        """Jump a whole cluster's cursor to a genuine historical extreme window.

        Synthesizing a front by adding a constant to temperature produces a
        physically impossible reading and the detector rightly calls it a sensor
        fault. Real observations from a real heat surge stay internally
        consistent across every sensor and every station in the cluster, which
        is what makes the spatial channel cancel and the verdict come out as
        POTENTIAL GENUINE METEOROLOGICAL EVENT.
        """
        import pandas as pd

        members = config.CLUSTERS.get(cluster) or []
        if not members:
            raise ValueError(f"unknown cluster {cluster!r}")

        temp = self._wide["temp"][members].mean(axis=1)
        # Deviation from the cluster's own (month, hour) climatology -- NOT raw
        # temperature. The detector scores anomalies, so picking the hottest raw
        # window just selects midday in a warm month; picking the largest
        # departure from normal selects weather that is actually unusual.
        clim = temp.groupby([temp.index.month, temp.index.hour]).transform("mean")
        dev = temp - clim
        # forward-looking mean: value at i is the mean of the `ticks` hours FROM i
        fwd = dev.rolling(ticks).mean().shift(-(ticks - 1))

        # Search whole-day offsets only, so hour-of-day stays aligned and the
        # climatology cell the detector consults still matches the clock.
        # Same calendar month too: the detector looks up climatology by the
        # *tick's* (month, hour), so a February window spliced into a December
        # replay would be scored against the wrong seasonal baseline.
        n = len(self.index)
        month = self.index[min(self.cursor, n - 1)].month
        cands = [i for i in range(self.cursor % 24, n - ticks, 24)
                 if i != self.cursor and self.index[i].month == month]
        if not cands:
            raise ValueError(
                "no aligned same-month window available to stage a regional event")
        def departure(i: int) -> float:
            v = fwd.iloc[i]
            # Magnitude, not signed value. A cold snap is every bit as much a
            # genuine regional event as a heat surge, and ranking by the signed
            # maximum silently discards it -- measured on this dataset, the NW
            # cluster's best warm window departs +8.0C while its best cold one
            # departs -12.7C, so picking "warmest" threw away the strongest
            # evidence available.
            return abs(v) if v == v else -1.0

        best = max(cands, key=departure)

        offset = best - self.cursor
        for sid in members:
            self.offset[sid] = offset
        self._regional_left = ticks
        self._regional_cluster = cluster
        return {"cluster": cluster, "stations": members, "ticks": ticks,
                "source_window": str(self.index[best]), "offset_hours": offset,
                "anomaly_c": round(float(fwd.iloc[best]), 1)}

    def clear_regional(self) -> None:
        self._regional_left = 0
        self._regional_cluster = None
        self.offset = {s: 0 for s in config.STATIONS}

    # -- iteration -----------------------------------------------------------
    def tick(self) -> list[dict[str, Any]]:
        self.discontinuity = False
        if self.cursor >= self.end_cursor:
            # Loop the tape; demos run long. Back to the START of the replay
            # window, NOT to index 0. Index 0 is the beginning of the archive,
            # which the models were fitted on -- replaying training rows makes
            # every residual optimistically small and the detector look better
            # than it is. The replay window is held-out data and stays that way.
            #
            # The jump is also a discontinuity: the reading after it is a year
            # away from the reading before it, and a rolling window spanning the
            # seam would score the seam itself as an anomaly at every station at
            # once. The flag tells the pipeline to drop that state.
            self.cursor = self.start_cursor
            self.discontinuity = True
        ts = self.index[self.cursor]
        out = []
        for s in config.STATIONS:
            i = max(0, min(len(self.index) - 1, self.cursor + self.offset[s]))
            r: dict[str, Any] = {"station_id": s, "timestamp": ts.to_pydatetime()}
            for p in config.PARAMS:
                v = self._wide[p][s].iloc[i]
                r[p] = None if v != v else float(v)   # NaN -> None
            out.append(r)

        self.cursor += 1
        if self._regional_left:
            self._regional_left -= 1
            if self._regional_left == 0:
                self.clear_regional()
        return out


class SimulatorSource:
    """Procedural random walk seeded from baselines.json. Fallback for when the
    real CSV is unavailable -- keeps the demo alive without a data dependency."""

    def __init__(self, baselines_path: Path | None = None, start: datetime | None = None) -> None:
        path = Path(baselines_path or (config.ARTIFACTS / "baselines.json"))
        self.baselines = json.loads(path.read_text()) if path.exists() else {}
        self.now = start or datetime.now()
        self.state: dict[tuple[str, str], float] = {}
        self.offset: dict[str, int] = {s: 0 for s in config.STATIONS}
        self.cluster_anom: dict[str, float] = {c: 0.0 for c in ("NW", "WC")}
        for sid, (_n, _la, _lg, cl) in config.STATIONS.items():
            if cl is None:
                self.cluster_anom[sid] = 0.0    # isolated stations get their own

    def _cell(self, station: str, param: str) -> tuple[float, float]:
        key = f"{self.now.month}_{self.now.hour}"
        cell = self.baselines.get(station, {}).get(key)
        if cell and param in cell:
            mean, std = cell[param]
            return float(mean), max(float(std), 0.1)
        fallback = {"temp": (27.0, 3.0), "humidity": (60.0, 10.0),
                    "pressure": (1008.0, 3.0), "rainfall": (0.0, 1.0)}
        return fallback.get(param, (0.0, 1.0))

    def trigger_regional(self, cluster: str, ticks: int = 12) -> dict[str, Any]:
        raise NotImplementedError(
            "Regional events need real correlated weather. Run SOURCE=replay for "
            "the genuine-event demo."
        )

    def clear_regional(self) -> None:
        pass

    def tick(self) -> list[dict[str, Any]]:
        """Parameters are DERIVED from temperature, not drawn independently.

        Drawing each sensor from its own distribution produces readings that are
        individually plausible and jointly impossible -- humidity wandering while
        temperature holds still. The cross-sensor channel exists precisely to
        catch that, so an independent-draw simulator makes the detector scream at
        its own output. Slopes below are the ordinary inverse relationships:
        warmer air holds relative humidity down and pressure falls.
        """
        # cluster-shared weather anomaly, so neighbours move together and the
        # spatial channel sees the coherence it was calibrated on
        for key in list(self.cluster_anom):
            prev = self.cluster_anom[key]
            self.cluster_anom[key] = 0.97 * prev + random.gauss(0, 0.5)

        out = []
        for s in config.STATIONS:
            cluster = config.STATIONS[s][3]
            anom = self.cluster_anom.get(cluster or s, 0.0)

            t_mean, t_std = self._cell(s, "temp")
            prev = self.state.get((s, "temp"), t_mean)
            temp = prev + 0.2 * (t_mean + anom - prev) + random.gauss(0, t_std * 0.15)
            t_lo, t_hi = config.PHYS["temp"]
            temp = max(t_lo, min(t_hi, temp))
            self.state[(s, "temp")] = temp
            dt = temp - t_mean

            r: dict[str, Any] = {"station_id": s, "timestamp": self.now,
                                 "temp": round(temp, 2)}
            for p, slope in (("humidity", -1.4), ("pressure", -0.25)):
                mean, std = self._cell(s, p)
                val = mean + slope * dt + random.gauss(0, std * 0.12)
                lo, hi = config.PHYS[p]
                val = max(lo, min(hi, val))
                self.state[(s, p)] = val
                r[p] = round(val, 2)

            r["rainfall"] = round(max(0.0, random.gauss(0, 0.4)), 2) if r["humidity"] > 88 else 0.0
            out.append(r)

        self.now += timedelta(hours=1)
        return out


class IngestSource:
    """No tape at all -- readings arrive by POST /ingest from real hardware.

    SOURCE=ingest is what a field deployment runs. The pipeline's internal clock
    stops driving the feed and the stations themselves set the cadence, which is
    the only arrangement that makes sense once the readings are real: an ESP32
    node wakes on its own schedule, and a node that has gone quiet is a fact to
    detect (RCA rule 5), not a tick to skip.
    """

    def __init__(self) -> None:
        self.offset: dict[str, int] = {s: 0 for s in config.STATIONS}
        self.discontinuity = False

    def trigger_regional(self, cluster: str, ticks: int = 12) -> dict[str, Any]:
        raise NotImplementedError(
            "Regional events are spliced from archived weather. Run SOURCE=replay "
            "for that demo; with SOURCE=ingest the real stations supply the data."
        )

    def clear_regional(self) -> None:
        pass

    def tick(self) -> list[dict[str, Any]]:
        return []


def build_source(kind: str | None = None):
    kind = (kind or config.SOURCE).lower()
    if kind == "ingest":
        return IngestSource()
    if kind == "replay":
        try:
            return ReplaySource(start=config.REPLAY_START)
        except FileNotFoundError as e:
            print(f"[sources] {e}\n[sources] falling back to simulator")
            return SimulatorSource()
    return SimulatorSource()

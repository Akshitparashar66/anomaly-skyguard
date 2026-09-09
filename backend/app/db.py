"""Database setup. Plain Postgres -- no TimescaleDB extension required.

At 8 stations the write volume is trivial (~12k rows/day at one reading per
minute), so a BRIN index on the timestamp column covers the time-range queries
the dashboard makes. Hypertables would add an operational dependency for no
measurable gain at this scale.

DATABASE_URL is the only thing tying the app to a particular server, so pointing
it at a hosted Postgres later is a one-line change.
"""
from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from . import config
from .models import Base, Station

_url = config.DATABASE_URL
_kw: dict = {"pool_pre_ping": True}
if _url.startswith("sqlite"):
    _kw["connect_args"] = {"check_same_thread": False}

engine = create_engine(_url, **_kw)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    if not _url.startswith("sqlite"):
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS readings_ts_brin "
                "ON readings USING BRIN (timestamp)"))
    seed_stations()


def seed_stations() -> None:
    with SessionLocal() as db:
        existing = {s.station_id for s in db.query(Station).all()}
        for sid, (name, lat, lng, cluster) in config.STATIONS.items():
            if sid in existing:
                continue
            db.add(Station(station_id=sid, name=name, lat=lat, lng=lng,
                           cluster_id=cluster, health_score=100.0))
        db.commit()

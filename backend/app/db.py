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

def _make_engine(url: str):
    kw: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
    else:
        # Without a timeout a dead network hangs startup indefinitely instead of
        # failing over -- which on demo day looks like a crash, not a fallback.
        kw["connect_args"] = {"connect_timeout": config.DB_CONNECT_TIMEOUT}
        kw["pool_recycle"] = 300
    return create_engine(url, **kw)


def _resolve():
    """Return (engine, url) for the first database that actually answers."""
    primary = config.DATABASE_URL
    try:
        eng = _make_engine(primary)
        with eng.connect() as c:
            c.execute(text("select 1"))
        return eng, primary
    except Exception as e:                       # noqa: BLE001
        fallback = config.DATABASE_URL_FALLBACK
        if not fallback or fallback == primary:
            raise
        print(f"[db] primary database unreachable ({type(e).__name__}); "
              f"falling back to {fallback.split('://')[0]}")
        return _make_engine(fallback), fallback


engine, _url = _resolve()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    _ensure_columns()
    _ensure_brin_index()
    seed_stations()


def _ensure_columns() -> None:
    """Add columns that exist on the models but not yet in the database.

    `create_all` creates missing TABLES and nothing else -- it will not touch a
    table that already exists. So shipping a new field (corrected_value,
    health_trend, ...) against a database created by an earlier version leaves
    every query failing on a column that is not there. That is not a
    hypothetical: the hosted Supabase instance and any local skyguard.db
    predate these fields.

    Full migrations are out of scope for this project by the same reasoning that
    excluded TimescaleDB -- an operational dependency for no gain at eight
    stations. What is needed is narrow and safe: compare the model metadata
    against the live schema and ADD what is missing. Only nullable columns and
    columns with a default are eligible, because adding a NOT NULL column with
    no default to a populated table cannot succeed. Anything else -- a dropped
    column, a changed type -- is deliberately left alone and reported, since
    silently rewriting a populated column is not a thing a startup path should
    do unattended.
    """
    from sqlalchemy import inspect
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            if not (col.nullable or col.default is not None
                    or col.server_default is not None):
                print(f"[db] {table.name}.{col.name} is missing and cannot be "
                      f"added automatically (NOT NULL, no default) -- "
                      f"migrate manually")
                continue
            ddl = col.type.compile(engine.dialect)
            default = ""
            if col.default is not None and getattr(col.default, "is_scalar", False):
                v = col.default.arg
                default = f" DEFAULT {v!r}" if isinstance(v, str) else f" DEFAULT {v}"
            try:
                with engine.begin() as conn:
                    conn.execute(text(
                        f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {ddl}{default}'))
                print(f"[db] added {table.name}.{col.name} ({ddl})")
            except Exception as e:               # noqa: BLE001
                print(f"[db] could not add {table.name}.{col.name}: "
                      f"{type(e).__name__}: {e}")


def _ensure_brin_index() -> None:
    """Create the readings timestamp index, but never let it block startup.

    This used to run CREATE INDEX unconditionally on every boot. Even with
    IF NOT EXISTS that statement takes a lock on `readings`, so if any other
    process holds one -- a previous uvicorn worker that has not exited cleanly,
    which is routine under --reload -- it waits until the server's statement
    timeout and then kills startup outright. The app refused to boot because an
    optional index could not be created.

    So: look first, and treat a failure as a missing optimisation rather than a
    fatal error.
    """
    if _url.startswith("sqlite"):
        return
    try:
        with engine.connect() as conn:
            exists = conn.execute(text(
                "SELECT 1 FROM pg_indexes WHERE indexname = 'readings_ts_brin'"
            )).first()
            if exists:
                return
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '3s'"))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS readings_ts_brin "
                "ON readings USING BRIN (timestamp)"))
        print("[db] created readings_ts_brin")
    except Exception as e:                       # noqa: BLE001
        print(f"[db] could not create readings_ts_brin ({type(e).__name__}); "
              f"continuing without it -- queries still work, just slower")


def seed_stations() -> None:
    with SessionLocal() as db:
        existing = {s.station_id for s in db.query(Station).all()}
        for sid, (name, lat, lng, cluster) in config.STATIONS.items():
            if sid in existing:
                continue
            db.add(Station(station_id=sid, name=name, lat=lat, lng=lng,
                           cluster_id=cluster, health_score=100.0))
        db.commit()

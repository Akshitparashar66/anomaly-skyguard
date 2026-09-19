# SkyGuard backend

FastAPI + WebSocket service. Ingests readings, scores them against the models
trained in `ml/train_skyguard.ipynb`, and pushes verdicts to the dashboard.

## Run it

```bash
docker run -d --name skyguard-db -e POSTGRES_PASSWORD=skyguard -p 5432:5432 postgres:16
cd backend
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/docs. `GET /health` tells you whether scoring is live.

Two things must be in place or the service runs degraded:

| Needed | Where | If missing |
|---|---|---|
| `skyguard_artifacts.zip` contents | `backend/ml_artifacts/` | scoring disabled, every verdict is `SCORING DISABLED` |
| `skyguard_raw.csv` from Colab | `backend/app/data/` | falls back to the procedural simulator |

`models.joblib` itself is not committed at 20 MB uncompressed; it ships inside
`ml/skyguard_artifacts.zip` (7.7 MB) instead, which is the same content. Unzip
that into `backend/ml_artifacts/` before the first run. Retraining replaces the
zip rather than adding another 20 MB blob to git history each time.

**Pin scikit-learn to the version in `manifest.json`** (currently 1.6.1). Loading
a joblib model under a different minor version warns and can silently misbehave.

## How a fault reaches the detector

```
source → FaultInjector → validate → score → fuse → RCA → alert → WebSocket
         ^ dashboard
```

The injector sits immediately after the source and before anything that reasons
about the data, so validation, scoring and RCA all see an ordinary reading. The
detector has no way to know an injection happened — which is what makes a live
demo honest rather than a scripted animation.

## Demo control

```bash
# sensor fault on one station
curl -X POST localhost:8000/simulator/inject \
  -H 'content-type: application/json' \
  -d '{"kind":"spike","station_id":"DEL","param":"temp","duration_ticks":8}'

# genuine regional event across the whole NW cluster
curl -X POST localhost:8000/simulator/inject \
  -H 'content-type: application/json' \
  -d '{"kind":"regional-event","cluster":"NW","duration_ticks":12}'

curl -X POST localhost:8000/simulator/reset
```

`kind` is one of `spike`, `drift`, `stuck`, `corruption`, `comm-failure`,
`missing`, `regional-event`.

### Why regional events are not synthesized

Adding a constant to temperature produces a physically impossible reading —
temperature moves while humidity, pressure and wind do not — and the cross-sensor
channel correctly reports that as a **sensor fault**. Measured: cross-sensor
scored 1.00 on a fabricated "regional event".

So `regional-event` instead jumps the whole cluster's replay cursor to a genuine
historical window with a large departure from climatology. Every sensor at every
station in the cluster moves together because it is real observed weather. Two
constraints keep it honest:

- the jump is a whole number of **days**, so hour-of-day stays aligned and each
  reading is still scored against the right `(month, hour)` climatology cell
- the source window is in the **same calendar month**, so the seasonal baseline
  matches

Measured through the full pipeline on a matched data/model pair: spatial score
**0.13** for a regional front vs **1.00** for a single-station fault — a 0.87
separation, which is the discrimination the whole project rests on.

## Verified

`verify.py` runs the real pipeline end to end against the ERA5 replay and checks
every claim the service makes about itself. Current state: **15 passed, 0
failed**.

| Check | Result |
|---|---|
| Flag rate at Suspicious on untouched data | 7.66% |
| Readings blaming a healthy sensor | 0.37% |
| Injected faults detected with the right shape + override set | 8/8 |
| Severity and verdict never disagree | 0 rows |
| Regional event blamed on a sensor | 0 |
| Three-parameter set (temp, humidity, pressure) | 15/15, 8/8 |

Fault injection, reported as the alert an operator actually sees:

| Injection | Shape | Severity | Verdict |
|---|---|---|---|
| spike (Delhi, Chennai) | Spike | Critical | SENSOR MALFUNCTION |
| drift (Bhopal, Jaipur) | Drift | Critical | SENSOR MALFUNCTION |
| stuck (Kolkata, Mumbai) | Stuck | Critical | POSSIBLE STUCK SENSOR |
| corruption (Chennai) | Corruption | Critical | DATA CORRUPTION |
| comm-failure (Pune) | Comm-failure | High | COMMUNICATION FAILURE |

## Modes

| Env | Effect |
|---|---|
| `SOURCE=replay` | accelerated real ERA5 playback (default, demo) |
| `SOURCE=simulator` | procedural fallback if the CSV is missing |
| `SOURCE=ingest` | real hardware pushes readings to `POST /ingest` (see `docs/EDGE_ESP32.md`) |

The scored parameter set is not a mode. Temperature, humidity and pressure are the
only three the system carries, which is what the problem statement's "using only"
wording names. That requires `python ml/train_core3.py` to have been run: the base
bundle's cross-sensor models predict from wind, which this build no longer has, so
the engine disables scoring rather than run a consistency channel pinned at zero.

## Known gaps

- **Flag rate is ~7.5% against a 5% contract.** Established as genuine seasonal
  drift rather than a tunable: calibration measured Jul-Nov and deployed into
  December flags ~11%, adaptive recalibration pulls it to 7.5%, and neither a
  shorter calibration window (10.8% at 45 days vs 11.3% at 150) nor a faster
  adaptation cadence (7.62% vs 7.83%) closes it. The durable fix is a seasonally
  stratified split in the notebook, which needs a Colab re-run. The operationally
  meaningful figure -- readings that blame a *healthy sensor* -- is 0.37%.
- `IsolationForest` is loaded but still not surfaced as RCA evidence.
- The stored `training_signal` is clean but nothing consumes it; there is no
  retraining pipeline.
- Degradation forecasting is condition-based trend extrapolation, not a learned
  time-to-failure model, and is labelled as such wherever it surfaces.

## Schema changes

`init_db()` adds columns that exist on the models but not yet in the database
(`_ensure_columns`). `create_all` only creates missing *tables*, so shipping a
new field against a database made by an earlier version would otherwise leave
every query failing on a column that is not there. Only nullable/defaulted
columns are added automatically; anything else is reported and left alone.

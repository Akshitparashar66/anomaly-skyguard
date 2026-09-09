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

`models.joblib` is 20 MB and deliberately **not** committed — retraining would add
another 20 MB to git history every time. Share the zip directly, or regenerate
from the notebook.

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

End-to-end against SQLite with the real ERA5 artifacts loaded:

| Injection | Peak score | Verdict |
|---|---|---|
| spike (Delhi) | 1.00 | SENSOR MALFUNCTION |
| drift (Bhopal, isolated) | 0.70 | SENSOR MALFUNCTION |
| stuck (Kolkata, isolated) | 0.75 | POSSIBLE STUCK SENSOR |
| corruption (Chennai) | 0.95 | DATA CORRUPTION |
| comm-failure (Pune) | 0.90 | COMMUNICATION FAILURE |

## Known gaps

- **False-alarm rate is ~9.6% on real ERA5**, worst at Chennai (21%). The score
  calibration in the notebook (`KNOT_Q`) was fitted to ERA5 history, not to
  whatever the demo actually replays. Re-measure against the running pipeline and
  re-fit before demo day.
- `IsolationForest` is loaded but not yet surfaced as RCA evidence.
- Sensor health decay is implemented; the 24h-window term from CLAUDE.md is
  approximated by the per-tick anomaly score rather than a true trailing average.

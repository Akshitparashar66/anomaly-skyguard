# SkyGuard AI

**Automatic Weather Station Anomaly Detection & Root Cause Analysis**

> SkyGuard doesn't just detect anomalies — it determines whether the sensor is failing or the atmosphere is changing.

Built for **Smart India Hackathon 2026** (Problem ID: SIH26073). SkyGuard is a real-time monitoring system for a network of 8 Automatic Weather Stations (AWS) across India, combining temporal, spatial, and cross-sensor analysis to detect anomalies and automatically diagnose their root cause.

---

## Table of Contents

- [Key Features](#key-features)
- [Architecture](#architecture)
- [Stations](#stations)
- [Detection Methodology](#detection-methodology)
- [Root Cause Analysis (SkyGuard Explains)](#root-cause-analysis-skyguard-explains)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [ML Artifacts](#ml-artifacts)
  - [Backend Setup](#backend-setup)
  - [Frontend Setup](#frontend-setup)
- [Environment Variables](#environment-variables)
- [API Reference](#api-reference)
- [Examples](#examples)
- [Data Sources](#data-sources)
- [Frontend Pages](#frontend-pages)
- [Database & Security](#database--security)
- [Documentation](#documentation)
- [License](#license)

---

## Key Features

| # | Feature | Description |
|---|---------|-------------|
| 1 | **Three-Channel Anomaly Scoring** | Temporal, spatial, and cross-sensor scores fused into a calibrated final score |
| 2 | **Automated Root Cause Analysis** | 7 distinct diagnostic verdicts — from sensor malfunction to genuine weather events |
| 3 | **Sensor Health Score** | Rolling 0–100 composite per station, decaying with data quality issues and anomalies |
| 4 | **Confidence-Aware Prioritization** | Alerts sorted by `confidence × severity_weight`, not just recency |
| 5 | **Operator Triage** | Acknowledge / Override with type-aware reason dropdowns; overrides never delete records |
| 6 | **Live Dashboard** | Interactive India map, real-time WebSocket updates, trend charts, KPI cards |
| 7 | **Fault Injection Simulator** | Inject spike, drift, stuck, corruption, comm-failure, and regional events on demand |
| 8 | **Historical Trend & Pattern Analysis** | Per-station sensor trends with contextual anomaly overlays |
| 9 | **Email Notifications** | Optional SMTP alerts for High/Critical severity, throttled per open alert |
| 10 | **Auto-Resolution** | Alerts self-close after 5 consecutive sub-threshold readings (hysteresis) |
| 11 | **Corrected Value Estimation** | Modelled replacement for readings whose verdict blames the sensor — never for genuine weather, and never overwriting the raw observation |
| 12 | **Predictive Maintenance** | Health *trajectory* projected to a service threshold, so a dispatch queue can be planned before failure |
| 13 | **Exact Shapley Attribution** | Per-channel contribution of every score, in closed form — SHAP's guarantees without the sampling |
| 14 | **Three Parameters, Enforced** | Temperature, humidity and pressure are the only parameters scored — per the problem statement's "using only" wording, and not a flag that can be left in the wrong position |
| 15 | **ESP32 Edge Tier** | On-device triage cuts radio events 74% with every injected fault still reaching the server |

---

## Architecture

```
Data Source (ERA5 Replay / Simulator)
    │
    ▼
┌───────────────┐
│ Fault Injector │ ← Dashboard-controlled (spike, drift, stuck, etc.)
└───────┬───────┘
        │
        ▼
  Data Validation → Feature Engineering
        │
        ▼
┌───────────────────────────────┐
│  Temporal │ Spatial │ X-Sensor │  ← Three scoring channels
└───────────┴─────────┴─────────┘
        │
        ▼
   Score Fusion → Uncertain-State Check
        │
        ▼
   RCA Engine (SkyGuard Explains)
        │
        ▼
   Alert Generator → Email Notification (optional)
        │
        ▼
  ┌─────┴─────┐
  │ WebSocket  │ → React Dashboard
  │ REST API   │ → Reports / CSV Export
  └────────────┘
```

---

## Stations

8 stations across India, organized by spatial clusters:

| Cluster | Stations | Notes |
|---------|----------|-------|
| **North / NW** | Delhi (DEL), Jaipur (JAI), Chandigarh (CHD) | ~250–280 km apart; used for regional event demos |
| **West Coast** | Mumbai (BOM), Pune (PNQ) | ~150 km apart |
| **Isolated** | Bhopal (BHO), Kolkata (CCU), Chennai (MAA) | No spatial neighbours; ideal for sensor fault demos |

Isolated stations use adjusted fusion weights (`0.5×temporal + 0.15×spatial + 0.35×cross-sensor`) since spatial scores carry no information for them.

---

## Detection Methodology

### Scoring Channels

Each channel produces a raw residual, mapped to a **0–1 severity** through quantile calibration on held-out clean data (50th → 0.00, 95th → 0.40, 99th → 0.70, 99.5th → 1.00):

- **Temporal Score** — `|current - rolling_mean| / rolling_std` over a 24-reading window, calibrated
- **Spatial Score** — Station deviation from its own (month, hour) climatology minus the mean deviation of its cluster neighbours, calibrated
- **Cross-Sensor Score** — Each sensor predicted from the station's other sensors + time-of-year; the residual is the score

### Fusion

```
Clustered stations:  0.4 × temporal + 0.3 × spatial + 0.3 × cross_sensor
Isolated stations:   0.5 × temporal + 0.15 × spatial + 0.35 × cross_sensor
```

### Station-Level Calibration

The channel calibration above describes **one** parameter's **one** channel. A station is scored by the **worst of its four** modelled parameters, and comparing a maximum of four roughly independent tests against a single-test cutoff inflates the false-alarm rate several times over. Measured on untouched ERA5:

| Statistic | ≥ 0.40 on clean data |
|---|---|
| per-parameter temporal | 5.7% |
| station-level (max of 4) | 16.9% |
| per-parameter spatial | 10.5% |
| station-level | 47.7% |

End to end that flagged **24.5%** of clean readings and raised 63 alerts on data with nothing wrong with it. So the statistic the system actually decides on is calibrated in its own right, against a trailing window of clean held-out data (`backend/app/calibration.py`). Because calibration also drifts with the season — thresholds measured on Jul–Nov and deployed into December still flagged ~11% — the bands are then re-derived from live clean traffic as it accumulates.

`GET /health` reports whether the bands are bootstrapped, from what window, and whether they have adapted.

### Severity Bands

| Final Score | Band | False-Alarm Rate (clean data) |
|-------------|------|-------------------------------|
| 0.00 – 0.39 | Normal | — |
| 0.40 – 0.69 | Suspicious | ~5% |
| 0.70 – 0.84 | High | ~1% |
| 0.85 – 1.00 | Critical | < 0.5% |

These are the rates the calibration targets, and they hold for the *station-level* score the dashboard displays — not merely for an individual channel.

### Confidence

```
confidence = min(99, 50 + |final_score - nearest_threshold| × 100)
```

Distance from the nearest band boundary — scores sitting on a threshold are inherently low-confidence.

---

## Root Cause Analysis (SkyGuard Explains)

Six primary diagnostic rules, evaluated in order:

| # | Rule | Trigger | Category |
|---|------|---------|----------|
| 1 | **Sensor Malfunction** | High/Critical + high spatial + cross-sensor inconsistency | Score-based |
| 2 | **Potential Genuine Meteorological Event** | High/Critical + low spatial + cross-sensor consistency | Score-based |
| 3 | **Uncertain — Operator Review** | Scores disagree, no clear pattern | Score-based |
| 4 | **Possible Stuck Sensor** | Flatline (temp constant over 5-reading window, others changing) | Structural |
| 5 | **Communication Failure** | No data within expected interval | Structural |
| 6 | **Data Corruption** | Value outside physical sensor range | Structural |

A 7th outcome, **Suspicious — Monitor**, is returned in the 0.40–0.69 band.

Every output includes: **cause**, **confidence**, **evidence list**, and **recommended action**.

---

## Tech Stack

| Layer | Technologies |
|-------|-------------|
| **Frontend** | React 18, TypeScript, Tailwind CSS 3.4, React Leaflet, Recharts, React Router |
| **Backend** | Python 3, FastAPI, WebSockets, Uvicorn |
| **ML / Data** | Pandas, NumPy, SciPy, scikit-learn (Isolation Forest as secondary signal), Joblib |
| **Database** | Supabase (PostgreSQL 17, ap-south-1 Mumbai) with Row Level Security |
| **Fallback DB** | SQLite (auto-selected if Supabase is unreachable) |
| **Data Source** | Open-Meteo ERA5 reanalysis archive (free, keyless) |

---

## Project Structure

```
Skyguard/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI app, routes, WebSocket endpoint
│   │   ├── engine.py         # Anomaly detection & scoring engine
│   │   ├── pipeline.py       # Data ingestion + fault injection pipeline
│   │   ├── alerts.py         # Alert generation, resolution & RCA logic
│   │   ├── sources.py        # ERA5 replay & simulator data sources
│   │   ├── faults.py         # Fault injection (spike, drift, stuck, etc.)
│   │   ├── models.py         # SQLAlchemy ORM models
│   │   ├── db.py             # Database connection & fallback logic
│   │   ├── config.py         # Environment config
│   │   ├── ws.py             # WebSocket broadcast manager
│   │   └── data/             # ERA5 replay CSV (gitignored)
│   ├── migrations/
│   │   └── 001_rls.sql       # Row Level Security policies
│   ├── ml_artifacts/
│   │   ├── models.joblib     # Trained cross-sensor models
│   │   ├── baselines.json    # Station climatology baselines
│   │   ├── manifest.json     # Model metadata & calibration params
│   │   └── skyguard_scoring.py
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx  # Map + KPIs + live alerts + station detail
│   │   │   ├── Simulator.tsx  # Fault injection controls
│   │   │   └── Reports.tsx    # Alert log + CSV export + triage
│   │   ├── components/
│   │   │   ├── StationMap.tsx     # Interactive Leaflet map
│   │   │   ├── AlertPanel.tsx     # Confidence-aware live alert feed
│   │   │   ├── ExplainsPanel.tsx  # SkyGuard Explains RCA display
│   │   │   ├── TrendChart.tsx     # Recharts sensor trends
│   │   │   ├── StationDetail.tsx  # Per-station detail view
│   │   │   ├── KpiCards.tsx       # Network-wide KPI cards
│   │   │   ├── HealthBadge.tsx    # Station health score badge
│   │   │   └── SeverityBadge.tsx  # Alert severity indicator
│   │   ├── lib/               # API client, WebSocket store, types
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── package.json
│   └── vite.config.ts
├── ml/
│   ├── train_skyguard.ipynb   # Colab notebook: data fetch → train → export
│   └── train_skyguard.py      # Script equivalent of the notebook
├── docs/
├── DESIGN_NOTES.md            # Design rationale and measurements
└── .gitignore
```

---

## Getting Started

### Prerequisites

- **Python 3.10+**
- **Node.js 18+** and npm
- (Optional) Supabase project for hosted PostgreSQL — SQLite fallback works out of the box

### ML Artifacts

The trained models ship with the repository in `ml/skyguard_artifacts.zip`
(7.7 MB). Unzip it into `backend/ml_artifacts/` before the first run:

```bash
unzip ml/skyguard_artifacts.zip -d backend/ml_artifacts/
```

The replay dataset (`backend/app/data/skyguard_raw.csv`) is already in place,
so nothing needs downloading. `GET /health` will report
`calibration.bootstrapped: true` once both are present — if it reports false,
the severity bands are not yet meaningful.

To retrain from scratch instead:

```bash
# Option 1: Run the Colab notebook
# Open ml/train_skyguard.ipynb in Google Colab

# Option 2: Run the training script locally
cd ml
python train_skyguard.py
```

This fetches ERA5 reanalysis data from Open-Meteo (free, no API key), trains cross-sensor models, computes calibration quantiles, and exports artifacts.

### Backend Setup

```bash
cd backend

# Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux

# Install dependencies
pip install -r requirements.txt

# Configure environment
copy .env.example .env        # Windows
# cp .env.example .env        # macOS / Linux
# Edit .env with your Supabase credentials (or leave DATABASE_URL empty for SQLite)

# Start the backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The backend starts at `http://localhost:8000`. API docs are available at `http://localhost:8000/docs`.

### Frontend Setup

```bash
cd frontend

# Install dependencies
npm install

# Start the dev server
npm run dev
```

The frontend starts at `http://localhost:5173` and connects to the backend at `localhost:8000`.

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | — | Supabase session pooler URI (`postgresql+psycopg://...`) |
| `DATABASE_URL_FALLBACK` | `sqlite:///./skyguard-local.db` | Auto-takeover if primary DB is unreachable |
| `DB_CONNECT_TIMEOUT` | `15` | Seconds before switching to fallback DB |
| `SOURCE` | `replay` | Data source: `replay` (ERA5) or `simulator` (procedural) |
| `REPLAY_CSV` | `app/data/skyguard_raw.csv` | Path to ERA5 replay data |
| `TICK_SECONDS` | `2.0` | Interval between simulated readings |
| `REPLAY_START` | `2024-09-01` | First archive hour to replay (blank = last 30 days) |
| `REPLAY_DAYS` | `30` | Length of the replay window before it loops |
| `ARTIFACTS_DIR` | `ml_artifacts` | Directory containing trained models |
| `ALERT_THRESHOLD` | `0.70` | Score at which an alert opens (High band, 1% of clean readings) |
| `ALERT_CLEAR_THRESHOLD` | `0.40` | Score it must fall back through before closing |
| `CLEAR_READINGS` | `15` | Consecutive clean readings before an alert auto-resolves |
| `SMTP_HOST` | — | SMTP server for email alerts (leave blank to disable) |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_USER` | — | SMTP username |
| `SMTP_PASS` | — | SMTP password |
| `ALERT_EMAIL_TO` | — | Recipient email for alert notifications |
| `DASHBOARD_URL` | `http://localhost:5173` | Dashboard URL included in email alerts |

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/stations` | All stations with current health scores |
| `GET` | `/stations/{id}/readings` | Historical readings for a station |
| `GET` | `/alerts` | Filtered alert list (by severity, station, date) |
| `GET` | `/alerts/export` | CSV export of alerts |
| `POST` | `/alerts/{id}/acknowledge` | Mark an alert as acknowledged |
| `POST` | `/alerts/{id}/override` | Override an alert with a reason |
| `POST` | `/simulator/inject` | Inject a fault scenario (spike, drift, stuck, corruption, comm-failure, missing, regional-event) |
| `POST` | `/simulator/reset` | Reset all active fault injections |
| `GET` | `/stations/{id}/corrected` | Series with modelled replacements for readings blamed on the sensor (raw values always returned alongside) |
| `GET` | `/maintenance` | Predicted degradation and maintenance requirement per station, ordered by urgency |
| `GET` | `/alerts/{id}/override-options` | Type-aware override vocabulary for this alert's shape |
| `POST` | `/ingest` | Accept readings pushed from real hardware (`SOURCE=ingest`) |
| `GET` | `/health` | Scoring state, **calibration trustworthiness**, and which parameters are being scored |
| `WS` | `/live` | Real-time WebSocket feed (readings, scores, alerts) |

`GET /health` is worth checking first: it reports whether the severity bands are
calibrated. Uncalibrated, the engine compares a worst-of-four statistic against
cutoffs measured for a single channel and over-reports roughly fivefold — so it
says whether to trust the badges at all.

Full interactive API docs available at `/docs` (Swagger UI) when the backend is running.

---

## Examples

Runnable, with no server or database required for the first two:

```bash
python examples/01_score_a_reading.py                 # sensor fault vs genuine weather
python examples/02_detect_from_csv.py --inject drift  # offline detection over any CSV
python examples/03_live_api.py                        # the full operator loop, live
python edge/measure_duty_cycle.py                     # edge energy + safety, measured
```

See [`examples/README.md`](examples/README.md).

---

## Data Sources

### What a "tick" is

A **tick** is one synchronised snapshot of the whole network: all 8 stations at a single instant, scored together. That is the unit of work rather than the individual reading, because the spatial channel asks "did this station's neighbours move the same way *at the same moment*" — a question that cannot be answered from readings that arrive station by station.

It is also why every temporal, spatial and cross-sensor number on the dashboard changes at once rather than drifting independently: they are all re-derived from the same snapshot, once per tick. Under `replay` a tick is one archive hour, delivered every `TICK_SECONDS` (default 2s), so the dashboard advances about an hour of weather every two seconds. The replay stays inside a bounded window — `REPLAY_START` for `REPLAY_DAYS` — and loops back to the start rather than running on into the next season.

SkyGuard supports two data source modes, configured via the `SOURCE` environment variable:

### `replay` (Default, Recommended)

Accelerated playback of real **ERA5 hourly reanalysis** data for all 8 stations. Fetched free and keyless from the [Open-Meteo Archive API](https://open-meteo.com/). Provides real correlations, diurnal cycles, and regional weather fronts — fast enough (~1 hour of history per 2 seconds) to look live.

### `simulator` (Fallback)

Procedural random walk seeded from `baselines.json`. Parameters are **derived from temperature** (not drawn independently) to preserve cross-sensor coherence. Auto-selected if the replay CSV is missing.

### Fault Injection

Faults are injected as a **pipeline layer** between the data source and the scoring engine:

```
source → FaultInjector → validation → scoring → RCA → alert → WebSocket
         ^ dashboard-controlled
```

The injector sits before anything that reasons about the data, so validation, scoring, and RCA all see an ordinary reading and cannot distinguish an injection from a real fault.

**Regional events** are not synthesized — instead, the replay cursor for an entire cluster jumps to a genuine historical window with a large departure from climatology, preserving physical consistency.

---

## Frontend Pages

### 1. Dashboard
Interactive India map (Leaflet) with color-coded stations and health badges, network-wide KPI cards, confidence-sorted live alert panel with severity-differentiated sounds, selected-station detail with sensor trend charts, historical patterns, and the SkyGuard Explains panel.

### 2. Simulator
Station selector and scenario buttons for injecting faults during demos. Kept separate from the Dashboard so it never leaks into a judge-facing view.

### 3. Reports
Filterable alert log table with CSV export, Acknowledge and Override controls with type-aware reason dropdowns.

---

## Database & Security

**Database**: Supabase-hosted PostgreSQL 17 (ap-south-1 Mumbai), with automatic SQLite fallback.

**Row Level Security** is enforced on all four tables (`Station`, `Reading`, `AnomalyScore`, `Alert`):

| Role | Permissions |
|------|------------|
| `anon` | None (not even SELECT) |
| `authenticated` | SELECT on all tables; UPDATE on alerts restricted to `acknowledged`, `status`, `training_signal` columns only |
| `postgres` (backend) | Full access (table owner, exempt from RLS) |

- No `DELETE` policy exists — overrides never delete records
- Column-level `GRANT` prevents operators from rewriting `anomaly_score` or `likely_cause`
- The free Supabase tier **pauses after ~1 week idle** — open the Supabase dashboard before any demo

---

## Documentation

| Document | What it covers |
|---|---|
| [`docs/USE_CASES.md`](docs/USE_CASES.md) | Nine operational use cases with measured evidence, coverage against the problem statement, and limitations stated plainly |
| [`docs/EDGE_ESP32.md`](docs/EDGE_ESP32.md) | Building the ESP32 edge node step by step — parts, wiring, flashing, and what can be demonstrated without hardware |
| [`DESIGN_NOTES.md`](DESIGN_NOTES.md) | Design decisions and the measurements behind them |
| [`backend/README.md`](backend/README.md) | Service operation, run modes, verification results, known gaps |
| [`examples/README.md`](examples/README.md) | The runnable examples |

---

## License

This project was built for Smart India Hackathon 2026. See repository for license details.

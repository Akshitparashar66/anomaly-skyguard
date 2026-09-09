# SkyGuard AI — Project Context (SIH26073)

Pitch: SkyGuard doesn't just detect anomalies — it determines whether the sensor
is failing or the atmosphere is changing.

## Architecture
Virtual AWS Simulator (8 stations) → Data Ingestion (FastAPI + WebSocket) →
Data Validation → Feature Engineering → [Temporal | Spatial | Cross-Sensor]
scores → Score Fusion → Uncertain-State Check → RCA Engine (SkyGuard Explains)
→ Alert Generator (+ Email Notification) → Dashboard (React) + Alert Log (CSV export)

## Stations (finalized, 8 total)
- North/NW cluster: Delhi, Jaipur (~280km from Delhi), Chandigarh (~250km from Delhi)
- West coast cluster: Mumbai, Pune (~150km from Mumbai)
- Isolated: Bhopal, Kolkata, Chennai
Regional-event demo → trigger Delhi+Jaipur (or the full NW cluster).
Sensor-fault demo → trigger any isolated station (unambiguous, no neighbor noise).
8 is the ceiling, not 10 — fewer live-data failure points on demo day.

## Detection formulas
- temporal_score = clamp(|current - rolling_mean| / rolling_std, 0, 1)
- spatial_score: high if only this station deviates while neighbors are normal;
  low if neighbors deviate coherently too. Isolated stations default to 0.5
  (neutral) with reduced weight in fusion.
- cross_sensor_score: physical consistency across temp/humidity/pressure/wind
  (e.g. rainfall with no humidity rise, or a temp spike with no pressure/wind
  change, is suspicious).
- final_score = 0.4×temporal + 0.3×spatial + 0.3×cross_sensor
  (temporal weighted highest — a station's own history is the most reliable
  baseline when spatial coverage is sparse; have this ready for judges)
- Severity: 0.00–0.39 Normal, 0.40–0.69 Suspicious, 0.70–0.84 High, 0.85–1.00 Critical
- confidence = min(99, 50 + (final_score - nearest_threshold) × 100)
- Uncertain state: if the three scores disagree with no clear pattern → UNCERTAIN,
  recommend operator review, never force a verdict
- data_quality = (valid_readings_received / expected_readings_in_window) × 100
  ("valid" = in physical range AND on schedule; computed live, never hardcoded)

## Sensor Health Score (0–100, per station) — USP 7
Rolling composite: starts at 100, decays with (a) trailing data_quality shortfall,
(b) average final_score over the last 24h, (c) a sharp drop when an alert is
Overridden as "Confirmed sensor fault." Recovers gradually after acknowledgment/
resolution. New stations with <1 window of history default to 100.

## RCA (SkyGuard Explains) decision logic, in order
1. High/Critical + high spatial + cross-sensor inconsistency → SENSOR MALFUNCTION
2. High/Critical + low spatial + cross-sensor consistency → POTENTIAL GENUINE
   METEOROLOGICAL EVENT
3. Scores disagree, no pattern → UNCERTAIN — OPERATOR REVIEW
4. Flatline (temp constant, others changing) → POSSIBLE STUCK SENSOR
5. No data within expected interval → COMMUNICATION FAILURE
6. Value outside physical sensor range → DATA CORRUPTION
Every output includes: cause, confidence, evidence list, recommended action.

## Notifications (email — real feature, core-adjacent)
Trigger: High/Critical severity only (Suspicious/Normal stay dashboard-only).
Throttle: one email per open alert, not per reading.
Content: station, parameter, observed vs. expected range, anomaly score,
likely cause, dashboard link.
Implementation: smtplib or SendGrid/Mailgun free tier, called right after the
Alert Generator step. Must be wrapped in try/except — a failed send never
blocks the alert pipeline or the WebSocket push.
SMS/push: future scope only, not built (free-tier SMS gateway reliability risk).

## Operator actions
- Acknowledge: alert seen, stays logged as valid, universal across all alert types.
- Override (type-aware reason dropdown, never deletes the record — status
  becomes "Overridden"):
  - Spike / Regional-event alerts → "Not an anomaly – genuine event" |
    "Correctly flagged"
  - Drift / Stuck / Corruption / Comm-failure alerts → "Confirmed sensor fault" |
    "Known issue – already ticketed" | "Incorrect severity"
  - Reason is stored as `training_signal` on the Alert — persisted cleanly,
    no retraining pipeline built this hackathon.

## Confidence-Aware Alert Prioritization — USP 9
Live alert feed sorts by confidence × severity_weight (Critical=4, High=3,
Suspicious=2), not raw recency.

## Data model
- Station: station_id, name, lat, lng, cluster_id, sensor_config, health_score
- Reading: reading_id, station_id, timestamp, temp, humidity, pressure,
  wind_speed, wind_dir, rainfall
- AnomalyScore: reading_id, temporal_score, spatial_score, cross_sensor_score,
  final_score, severity_band
- Alert: alert_id, station_id, severity, alert_type, observed_value,
  expected_range, change, anomaly_score, likely_cause, confidence,
  evidence[], recommended_action, timestamp, acknowledged (bool),
  status (open/acknowledged/overridden), training_signal
Store Reading + AnomalyScore + Alert in TimescaleDB (Postgres).

## API (FastAPI)
POST /simulator/inject (spike|drift|stuck|comm-failure|corruption|missing|regional-event)
POST /simulator/reset
GET /stations (includes health_score)
GET /stations/{id}/readings
GET /alerts (filter by severity/station/date)
GET /alerts/export
POST /alerts/{id}/acknowledge
POST /alerts/{id}/override (body: reason)
WS /live

## Frontend pages (consolidated from the spec's 7 to 3, for a 10-day build)
1. Dashboard — India map (8 stations, color-coded + health badge), KPI cards,
   confidence-aware-sorted live alert panel, severity-differentiated alert sound
   (demo-only), selected-station detail with sensor trend chart + Historical
   Trend/Pattern panel (USP 8, absorbs the spec's separate Analytics page) +
   SkyGuard Explains panel. This also absorbs the spec's separate Stations page
   — station browsing happens via the map, not a second list view.
2. Simulator — station selector + scenario buttons (demo-only, kept separate
   so it never leaks into the judge-facing dashboard).
3. Reports — alert log table with filters + CSV export + Acknowledge/Override
   controls (absorbs the spec's separate Anomalies page — same underlying data).
Settings page: explicitly dropped — optional/low-priority per spec, not worth
even a stub in this window.

## Tech stack
Frontend: React + TypeScript, Tailwind, React Leaflet, Recharts
Backend: Python, FastAPI, WebSockets
ML/Data: Pandas, NumPy, SciPy, scikit-learn (Isolation Forest = secondary signal only)
Database: PostgreSQL / TimescaleDB
Explicitly excluded unless spare time: Kafka, Kubernetes, microservices split,
SHAP, learned fusion weights, real IMD feed, edge deployment, Settings page

## Data source policy
All 8 stations run on a procedural random-walk simulator, seeded from real
historical data so baseline behavior looks authentic. Faults are injected as
functions (inject_spike, inject_drift, inject_stuck, etc.) at the ingestion
layer — the detector has no foreknowledge. Live IMD feed is optional/future:
if hooked up, falls back silently to the simulator on failure, never a
dependency for the demo.

## Style guardrails
Deep navy, slate grey, white/off-white, muted teal/blue, amber (warning),
muted red (critical), muted green (healthy). No neon gradients, no
glassmorphism, no glowing cards — professional govt/scientific look.
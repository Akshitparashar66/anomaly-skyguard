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
Each of the three channels produces a raw residual, then maps it to 0–1 through
quantiles measured on clean held-out data (the "knots": |resid| at the 50th,
95th, 99th and 99.5th percentile → 0.00, 0.40, 0.70, 1.00). So a severity band
states a false-alarm rate rather than a sigma count: 0.40 Suspicious = 5% of
clean readings, 0.70 High = 1%. Calibration happens on data the models never
trained on — residual spread measured on training rows is optimistically small
and floods the dashboard.

- temporal_score: |current - rolling_mean| / rolling_std over a 24-reading
  window, then calibrated. NOTE: the raw clamp(z, 0, 1) saturates at 1 sigma and
  measured a 64% false-alarm rate on real ERA5 — the calibration is what makes
  this channel usable.
- spatial_score: this station's deviation from its own (month, hour) climatology
  minus the MEAN deviation of its cluster neighbours, then calibrated. The
  neighbour weights sum to exactly 1 by construction; a fitted regression
  attenuates them below 1 (measured 0.72), which leaks a chunk of every genuine
  regional event into the sensor-fault verdict. Isolated stations default to 0.5
  (neutral) with reduced weight in fusion.
- cross_sensor_score: each sensor is predicted from the station's OTHER sensors
  plus time-of-year; the residual is the score. Real weather moves every sensor
  coherently, a failing sensor breaks the relationship.
- final_score = 0.4×temporal + 0.3×spatial + 0.3×cross_sensor
  (temporal weighted highest — a station's own history is the most reliable
  baseline when spatial coverage is sparse; have this ready for judges)
- Isolated stations (Bhopal, Kolkata, Chennai) fuse at 0.5×temporal +
  0.15×spatial + 0.35×cross_sensor. Spatial is pinned at 0.5 and carries no
  information for them, so its weight drops from 0.30 to 0.15 and that 0.15 goes
  to the two channels that still say something — mostly to cross-sensor, which is
  the only fault evidence available without neighbours. Both sets sum to 1.0.
- Severity: 0.00–0.39 Normal, 0.40–0.69 Suspicious, 0.70–0.84 High, 0.85–1.00 Critical
- Band gating for RCA uses max(final_score, temporal_score), not final_score
  alone. A genuine regional event has spatial ≈ 0 and cross-sensor ≈ 0 by
  definition, so its final_score caps at 0.40 and RCA rule 2 would be
  unreachable. The event's magnitude lives in the temporal channel.
- confidence = min(99, 50 + |final_score - nearest_threshold| × 100)
  (absolute distance from the nearest band boundary — a score sitting on a
  threshold is inherently low-confidence, and the unsigned form would push
  scores below a boundary under 50)
- Uncertain state: reached when the scores match NEITHER known pattern. It is
  deliberately not a spread test — wide spread between the three scores is the
  signature of both canonical cases (an event is high-temporal/low-spatial, a
  fault is low-temporal/high-spatial), so a spread test rejects exactly the two
  cases it should be classifying.
- data_quality = (valid_readings_received / expected_readings_in_window) × 100
  ("valid" = in physical range AND on schedule; computed live, never hardcoded)
  STATUS: range validity is implemented; the on-schedule half is not yet, so a
  late-transmitting station currently still scores 100%.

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
Rules 1–3 are score-based. Rules 4–6 are STRUCTURAL and answered on the raw
reading before scoring can help — rule 4 especially: a frozen sensor has zero
variance, so its temporal z-score sits near 0 however wrong the held value is,
and the score-based rules alone caught only 62% of injected stuck faults.
Flatline is detected over a SHORT trailing window (5 readings); the full
24-reading history still contains pre-fault variation and hides a fresh freeze.

A 7th outcome exists in the implementation: SUSPICIOUS - MONITOR, returned in
the 0.40–0.69 band where a deviation is real but below the action threshold.
The frontend must handle it alongside the six above.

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
- Alert: alert_id, station_id, severity, alert_type, parameter, observed_value,
  expected_range, change, anomaly_score, likely_cause, confidence,
  evidence[], recommended_action, timestamp, acknowledged (bool),
  status (open/acknowledged/resolved/overridden), training_signal
  'resolved' is set by the system, not a person: an alert closes itself once its
  parameter has sat below the alert threshold for 5 consecutive readings
  (hysteresis, so it cannot flap around the boundary). Without it an alert is
  immortal -- it opens at 0.40 and only ever escalates -- so on a live feed with
  a few percent false-alarm rate every station accumulates permanently open
  alerts and the dashboard reads as though the whole network is faulty. Measured
  before the fix: 31 open alerts across all 8 stations while all 8 scored Normal.
  Alert resolution is keyed on station+parameter, which is why the scoring engine
  reports every parameter's score and not just the worst one.
  alert_type and likely_cause answer DIFFERENT questions and must not be
  collapsed into one field:
    - alert_type = the SHAPE of the anomaly, inferred from the scores and the
      station's recent trajectory. One of: Spike | Drift | Stuck | Corruption |
      Comm-failure | Regional-event. This is what the Override reason dropdown
      keys off.
    - likely_cause = the RCA VERDICT (SENSOR MALFUNCTION, POTENTIAL GENUINE
      METEOROLOGICAL EVENT, etc). This is what SkyGuard Explains displays.
  A Spike whose verdict is SENSOR MALFUNCTION still offers the event-shaped
  Override reasons, because the operator is being asked "was this real weather?"
  — a question that only makes sense for a spike or a regional event, never for
  a stuck sensor.
Store Reading + AnomalyScore + Alert in Supabase (hosted PostgreSQL 17,
ap-south-1 Mumbai). TimescaleDB is NOT used: 8 stations is ~12k rows/day, where
a BRIN index on timestamp covers the dashboard's time-range queries and a
hypertable buys nothing for the added operational dependency.

Connection: the Supabase SESSION pooler on port 5432, not the direct connection
(IPv6-only, fails on most Indian ISPs) and not the transaction pooler (breaks
psycopg3's prepared statements). Driver prefix is `postgresql+psycopg://`.

A hosted database is the largest live failure point left in the stack, so it is
not allowed to be a hard dependency: `DATABASE_URL_FALLBACK` (default
`sqlite:///./skyguard-local.db`) takes over automatically if the primary does
not answer within `DB_CONNECT_TIMEOUT`. Same principle as the email send being
wrapped so it can never block the pipeline. Note the free tier PAUSES a project
after ~1 week idle — open the dashboard before any demo.

Row Level Security is mandatory here, and not as a formality. Supabase publishes
every `public` table through PostgREST, reachable with the project's anon key,
and that key ships inside browser bundles. Without RLS anyone holding it can read
the whole alert history and UPDATE or DELETE rows in it. `backend/migrations/
001_rls.sql` enables RLS on all four tables (default-deny), revokes the blanket
grants, and then:
  - anon        : nothing, not even SELECT
  - authenticated: SELECT on all four tables; UPDATE on alerts restricted by
                   COLUMN grant to (acknowledged, status, training_signal)
  - nobody      : DELETE or INSERT on readings/scores/alerts
Column-level GRANT is used for the operator triage rule because an RLS policy
gates which ROWS are writable, not which COLUMNS — a row-only rule would still
let an operator rewrite anomaly_score or likely_cause and launder the evidence.
The absence of a DELETE policy is what enforces CLAUDE.md's "Override never
deletes the record".
FastAPI connects as `postgres`, which OWNS the tables and is therefore exempt
from their policies (FORCE ROW LEVEL SECURITY is deliberately not set), so the
ingestion pipeline is unaffected. Verified: anon denied, authenticated read-only
plus triage, pipeline writes normally.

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
Database: Supabase / PostgreSQL 17 + RLS (no TimescaleDB — see Data model)
Explicitly excluded unless spare time: Kafka, Kubernetes, microservices split,
SHAP, learned fusion weights, real IMD feed, edge deployment, Settings page

## Data source policy
The source is pluggable and fault injection is a separate pipeline LAYER, not a
property of the source. That split is what lets the system run on real
observations and still break a sensor on demand from the dashboard.

    source → FaultInjector → validation → scoring → RCA → alert → WebSocket
             ^ dashboard-controlled

The injector sits immediately after the source and before anything that reasons
about the data, so validation, scoring and RCA all see an ordinary reading and
cannot know an injection happened.

- DEFAULT (`SOURCE=replay`): accelerated playback of real ERA5 hourly history
  for the 8 stations, ~1 hour of history per 2 seconds. Real correlations, real
  diurnal cycles, real regional fronts, and fast enough to look live. Fetched
  free and keyless from the Open-Meteo archive by ml/train_skyguard.ipynb.
- FALLBACK (`SOURCE=simulator`): procedural random walk seeded from
  baselines.json. Parameters are DERIVED from temperature, never drawn
  independently — independent draws produce readings that are individually
  plausible and jointly impossible, which makes the cross-sensor channel fire on
  the simulator's own output. Auto-selected if the replay CSV is missing.
- Sensor faults (spike/drift/stuck/corruption/comm-failure/missing) mutate one
  station's one parameter.
- Regional events are NOT synthesized. Adding a constant to temperature makes a
  physically impossible reading and the cross-sensor channel correctly calls it a
  sensor fault (measured 1.00). Instead the replay cursor for the whole cluster
  jumps to a genuine historical window with a large departure from climatology —
  constrained to whole-DAY offsets so hour-of-day stays aligned, and to the same
  calendar month so the seasonal baseline matches.
- Live IMD feed remains optional/future: if hooked up, falls back silently,
  never a dependency for the demo.

## Style guardrails
Deep navy, slate grey, white/off-white, muted teal/blue, amber (warning),
muted red (critical), muted green (healthy). No neon gradients, no
glassmorphism, no glowing cards — professional govt/scientific look.
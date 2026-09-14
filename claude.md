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
- STATION-LEVEL CALIBRATION (backend/app/calibration.py). The per-channel knots
  above describe ONE parameter's ONE channel. The engine scores a station by
  taking the WORST of its four modelled parameters, and comparing a maximum of
  four roughly independent tests against a single-test cutoff is the textbook
  multiple-comparisons error. Measured on untouched ERA5:
      per-parameter temporal ≥ 0.40 :  5.7%      station-level (max of 4) : 16.9%
      per-parameter spatial  ≥ 0.40 : 10.5%      station-level            : 47.7%
  End to end that flagged 24.5% of clean readings as Suspicious or worse and
  raised 63 alerts on data with nothing wrong with it. So the statistic the
  system actually decides on is calibrated in its own right, on a trailing
  window of clean held-out data, and the published number is that calibrated
  magnitude. After the fix: 4.8% over the same window.
  Two consequences worth knowing:
    * The internal statistic carries "headroom" — its channel scores extend
      linearly past the 99.5th percentile instead of clamping at 1.00. A maximum
      of clamped values is itself clamped: the 99th and 99.5th percentile of the
      station statistic both came out at exactly 1.00, which collapsed the
      calibration curve and made Critical unreachable. Only the published number
      clamps.
    * Calibration goes stale. Thresholds measured on Jul–Nov and deployed into
      December flagged ~11% against a 5% contract, and shortening the window did
      not help (10.8% at 45 days vs 11.3% at 150) — this is seasonal drift, not a
      stale window. The bands are therefore re-derived from live clean traffic as
      it accumulates (ADAPT_* in config.py). The adaptation window is deliberately
      long: calibrating on observed traffic means genuine anomalies are in the
      sample, and a threshold that chases them would mask the events it exists to
      report. At ~30 days pooled over 8 stations a 12-hour regional event is
      ~0.2% of the sample and cannot move a 95th percentile.
  GET /health reports whether the bands are bootstrapped, what window they came
  from, and whether they have adapted — i.e. whether to trust the badges.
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
  Both halves are implemented. The schedule half matters more than it sounds:
  counting only the readings that arrived scored an intermittent station a
  perfect 100%, which is backwards — a station reporting once every three hours
  on an hourly schedule has delivered one reading where three were due, and it
  looked healthier than a reliable station with a little noise. Missed slots are
  charged against the station (EXPECTED_INTERVAL_MINUTES, LATE_TOLERANCE).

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
Flatline is detected over a SHORT trailing window; the full 24-reading history
still contains pre-fault variation and hides a fresh freeze. The required run of
identical readings is PER PARAMETER, because sensor resolution differs and a
fixed 5 was measurably wrong: archived humidity is quantised to whole percent and
genuinely holds one value for five straight hours in 0.27% of real windows, which
produced false STUCK verdicts on untouched data. Measured natural rates by run
length — temp 0.013% at 5 and 0.002% at 6; humidity 0.272% at 5 and 0.006% at 8 —
give FLATLINE_MIN_RUN = {temp 6, humidity 8, pressure 5, wind_speed 5}. Requiring
companions to move by a fraction of their own spread was tried instead and
rejected: it removes only 43% of the natural humidity flatlines while also
rejecting genuine freezes that happen during a calm hour. At whole-percent
resolution a freeze simply is not distinguishable from calm air any sooner, and
the extra readings of latency are the honest price.

A 7th outcome exists in the implementation: SUSPICIOUS - MONITOR, returned in
the 0.40–0.69 band where a deviation is real but below the action threshold.
The frontend must handle it alongside the six above.

The band gate applies to ISOLATED stations too, and getting that wrong was
expensive. Because an isolated station has no spatial evidence, cross-sensor
consistency is its only discriminator — but testing that channel BEFORE the
High/Critical gate let such a station be declared SENSOR MALFUNCTION while still
in the Suspicious band, which rule 1 reserves for High/Critical. On a clean
replay month, 53 of the 70 false sensor-fault verdicts were exactly this
(isolated, magnitude 0.40–0.69) against zero from clustered stations, which were
gated correctly. A typical row read temporal 0.26 / cross 1.00 / magnitude 0.43:
the station's own history says nothing is wrong, and "monitor" is the honest
answer rather than "dispatch an engineer". Gating isolated stations the same way
cut readings that blame a healthy sensor from 1.30% to 0.33%.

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
  Shape is inferred from the station's recent TRAJECTORY, and that trajectory is
  read off the UNCLAMPED statistic. On the clamped 0–1 score a drift announces
  itself for a few readings and then stops: once the ramp pushes the score to
  1.00 the whole window reads 1.00, the rise from the window's head to its tail
  collapses to zero, and the shape flips back to "Spike" exactly when the fault
  is most severe. Observed on an injected drift at Jaipur — Drift through tick
  11, then Spike at 12 and 13, while the raw statistic was still climbing 2.02 →
  2.66 → 3.20 → 3.67. Because shape is revised every reading, the alert ended its
  life offering the operator "Not an anomaly – genuine event" for a ramping
  sensor.
  A Spike whose verdict is SENSOR MALFUNCTION still offers the event-shaped
  Override reasons, because the operator is being asked "was this real weather?"
  — a question that only makes sense for a spike or a regional event, never for
  a stuck sensor.
  Score/severity are a HIGH-WATER MARK and only ever rise; shape, verdict and
  evidence are the CURRENT INTERPRETATION and are revised on every reading.
  Conflating the two was a real bug: revision used to be gated on a rising
  score, so an alert kept whatever the first reading over threshold looked like.
  An injected freeze stayed filed as "Spike" for its whole life and therefore
  offered the operator "Not an anomaly – genuine event" for a sensor that was
  plainly dead. A fault only shows what it is over time — a drift looks like a
  spike until it keeps climbing, a freeze is invisible until enough identical
  readings accumulate.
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
  The replay applies exactly the cleaning the notebook applies before fitting
  (physically impossible values to NaN, short gaps interpolated). Skipping it is
  a train/serve skew: a junk row in the archive surfaced as a DATA CORRUPTION
  verdict no sensor caused. Injected corruption still reaches the detector,
  because the injector runs after the source — that is the point of the layering.
  When the tape runs out it loops back to the START OF THE REPLAY WINDOW, not to
  index 0. Index 0 is the beginning of the archive, which the models were fitted
  on; replaying training rows makes every residual optimistically small and
  flatters the detector. The loop is also a discontinuity — the next reading is a
  year from the last — so the source flags it and the pipeline drops the rolling
  windows rather than scoring across the seam and turning the whole map red.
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
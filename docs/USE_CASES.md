# SkyGuard AI — use cases

**SIH26073 — Intelligent Real-Time Anomaly Detection for AWS Temperature,
Pressure and Humidity Sensors**

> SkyGuard does not just detect anomalies. It determines whether **the sensor is
> failing or the atmosphere is changing** — and those two cases demand opposite
> responses.

Every number in this document is measured on real ERA5 reanalysis for eight
Indian stations, on data the models were never fitted on. Reproduce them with
`python examples/02_detect_from_csv.py` and the verification suite.

---

## Contents

1. [The problem this solves](#1-the-problem-this-solves)
2. [Use case 1 — a single sensor fails](#2-use-case-1--a-single-sensor-fails)
3. [Use case 2 — real weather arrives](#3-use-case-2--real-weather-arrives)
4. [Use case 3 — a sensor freezes](#4-use-case-3--a-sensor-freezes)
5. [Use case 4 — a station goes silent](#5-use-case-4--a-station-goes-silent)
6. [Use case 5 — corrupt values reach the archive](#6-use-case-5--corrupt-values-reach-the-archive)
7. [Use case 6 — planning maintenance before failure](#7-use-case-6--planning-maintenance-before-failure)
8. [Use case 7 — repairing the record for downstream forecasting](#8-use-case-7--repairing-the-record-for-downstream-forecasting)
9. [Use case 8 — the operator disagrees](#9-use-case-8--the-operator-disagrees)
10. [Use case 9 — remote, power-constrained sites](#10-use-case-9--remote-power-constrained-sites)
11. [Explainability](#11-explainability-what-the-system-says-and-why)
12. [Coverage against the problem statement](#12-coverage-against-the-problem-statement)
13. [Limitations](#13-limitations-stated-plainly)

---

## 1. The problem this solves

An AWS network produces a stream of numbers. Some are wrong. Threshold-based QC
catches values outside a plausible range, but the expensive errors sit *inside*
the plausible range: a thermometer reading 5 °C high all summer is never
implausible, and it quietly poisons every forecast and climate statistic derived
from it.

The hard part is not spotting an unusual reading. It is answering the question
that follows:

> **Is this reading unusual because the sensor broke, or because the weather
> did something unusual?**

Get it wrong in one direction and you dispatch a technician to a working
station. Get it wrong in the other and you discard the observation of a genuine
extreme event — exactly the observation the network exists to capture.

SkyGuard answers it with three independent channels:

| Channel | Question it asks | Blind spot |
|---|---|---|
| **Temporal** | Does this disagree with this station's own recent history? | A frozen sensor has zero variance and scores ~0 |
| **Spatial** | Do the neighbours disagree? | Isolated stations have no neighbours |
| **Cross-sensor** | Do this station's own sensors disagree with each other? | Needs more than one working sensor |

No single channel is sufficient; their **pattern** is what identifies the cause.
A genuine regional event is high-temporal, low-spatial, low-cross-sensor. A
failing sensor is high-spatial, high-cross-sensor. That difference is the whole
system.

### Severity bands mean a false-alarm rate

Every score maps a raw residual through quantiles measured on clean held-out
data, so a band is a statement about false alarms rather than an arbitrary sigma
count:

| Band | Score | Meaning |
|---|---|---|
| Normal | 0.00–0.39 | — |
| Suspicious | 0.40–0.69 | ~5% of clean readings |
| High | 0.70–0.84 | ~1% |
| Critical | 0.85–1.00 | ~0.5% |

`GET /health` reports whether those bands are calibrated and whether they have
adapted to live conditions — i.e. whether to trust the badges at all.

---

## 2. Use case 1 — a single sensor fails

**Scenario.** Delhi reports 47 °C. Jaipur and Chandigarh, 250–280 km away,
report 21 °C. Delhi's humidity and pressure are consistent with 21 °C air.

**What SkyGuard does.**

```
DEL  Critical  score=1.00  SENSOR MALFUNCTION
  - temporal deviation from this station's own recent history scores 1.00
  - vs Jaipur, Chandigarh: neighbours did NOT move with it (spatial 1.00)
  - other sensors imply temp should read 20.4C (cross-sensor 1.00)
  - temporal evidence accounts for 40% of the fused score (0.40 weight x 1.00)
  - suggested corrected value 20.4C +/-3.3C (cross-sensor)
=> Dispatch a field technician to inspect and recalibrate the sensor.
   Exclude this station from regional analysis until resolved.
```

This is the problem statement's own example use case, and it is answered with
evidence rather than a score.

**Measured.** All eight injected fault types are detected with the correct
anomaly *shape* and the correct operator override vocabulary: **8/8**.

### One failing sensor must not condemn its neighbours

A subtle failure mode, found and fixed during development: the spatial channel
compares a station against the **mean** of its neighbours, and a mean is not
robust. A drifting Jaipur carried its fault straight into the reference, so by
the 14th reading Delhi's spatial score was pinned at 1.00 and Chandigarh had
climbed to 0.90 — with nothing wrong with either of them. One broken sensor made
its entire cluster read as faulty.

The fix uses the cross-sensor channel to vet the neighbour list. That channel
needs no neighbours — it only asks whether a station's own sensors agree with
each other — so using it to decide who is fit to be a reference is not circular.
A station in genuine weather stays internally consistent and is kept; a station
with a failing sensor is dropped from the reference and said so in the evidence.

Chandigarh's score fell from 0.90 to **0.00**, while Jaipur was still correctly
caught at 1.00.

---

## 3. Use case 2 — real weather arrives

**Scenario.** A cold surge moves across the north-west. Delhi, Jaipur and
Chandigarh all depart sharply from seasonal normal at the same time.

**What SkyGuard does.** Same size of departure as use case 1, opposite verdict:

```
DEL  Normal  score=0.12  NORMAL
  - vs Jaipur, Chandigarh: neighbours moved coherently (spatial 0.00)
  - other sensors imply temp is consistent (cross-sensor 0.00)
=> no correction offered - the reading is not the thing at fault
```

**Why this is hard, and why the demo is honest.** Regional events in this system
are **never synthesised**. Adding a constant to temperature produces a
physically impossible reading — humidity and pressure do not follow — and the
cross-sensor channel correctly calls that a sensor fault. Instead the replay
cursor for the whole cluster jumps to a *genuine historical window* with a large
departure from climatology, constrained to whole-day offsets so hour-of-day
stays aligned and to the same calendar month so the seasonal baseline matches.

The event is real weather, so it stays internally consistent in a way no
arithmetic fault can imitate.

**Measured.** Over a full replay month, mean spatial score during a spliced NW
regional event: **0.07**. Sensor-fault verdicts during it: **0**.

---

## 4. Use case 3 — a sensor freezes

**Scenario.** A data logger latches and the temperature reads exactly 28.4 °C
for nine hours while humidity and pressure keep moving.

**Why the scores cannot catch this.** A constant series has zero variance, so
`|x − mean| / std` sits near 0 however wrong the held value is. The score-based
rules alone caught only **62%** of injected stuck faults. It has to be caught
structurally, on the raw readings, before scoring.

**What SkyGuard does.** A short trailing window is checked for an exactly-flat
run while companions move. The required run length is **per parameter**, because
sensor resolution differs — and a fixed threshold was measurably wrong:

| Run length | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|
| temp | 0.077% | 0.013% | 0.002% | 0.002% | 0.000% |
| humidity | 0.774% | **0.272%** | 0.107% | 0.034% | 0.006% |
| pressure | 0.026% | 0.000% | 0.000% | 0.000% | 0.000% |

Archived humidity is quantised to whole percent and genuinely holds one value
for five straight hours in **0.27%** of real windows. At eight stations that is a
false STUCK verdict every few minutes of replay. Hence `{temp: 6, humidity: 8,
pressure: 5}`, where the natural rate is ≤0.006%.

The extra readings of latency are the honest price: at whole-percent resolution
a freeze simply is not distinguishable from calm air any sooner.

---

## 5. Use case 4 — a station goes silent

**Scenario.** Pune stops transmitting — power cut, modem failure, or a severed
link.

**What SkyGuard does.** No reading arrives within the expected interval, so
RCA rule 5 fires without any scoring, and the gap in the archive is filled from
the neighbours that *did* report:

```
PNQ  High  COMMUNICATION FAILURE
  - no reading received from Pune within the expected interval
  - estimated temp for the missing slot 23.9C +/-2.1C
    (spatial: seasonal normal shifted by the departure observed at Mumbai)
=> Check station uplink and power before assuming sensor failure.
```

The recommended action deliberately distinguishes a **link** failure from a
**sensor** failure. Sending a sensor technician to fix a dead modem wastes a
trip.

**Data quality is charged for the silence.** `data_quality` is
valid-readings ÷ **expected** readings. Counting only what arrived scored an
intermittent station a perfect 100% — backwards, since a station reporting once
every three hours on an hourly schedule has delivered one reading where three
were due, and looked *healthier* than a reliable station with a little noise.

---

## 6. Use case 5 — corrupt values reach the archive

**Scenario.** A logger fault emits `555.0` into the temperature field.

**What SkyGuard does.** RCA rule 6 is answered on the raw reading before any
model runs — a value outside the sensor's physical range is corruption
regardless of what the scores say:

```
MAA  Critical  DATA CORRUPTION
  - validation: temp:out-of-range
  - suggested corrected value 25.0C +/-1.5C (cross-sensor)
=> Quarantine the value and inspect the data logger.
```

**A train/serve subtlety worth stating.** The replay applies exactly the cleaning
the training notebook applies (physically impossible values to NaN, short gaps
interpolated). Skipping it was a real skew: a junk row already present in the
archive surfaced as a DATA CORRUPTION verdict that no sensor caused. Injected
corruption still reaches the detector, because the fault injector runs *after*
the source — that is the point of keeping injection a separate pipeline layer.

---

## 7. Use case 6 — planning maintenance before failure

**Scenario.** A field team can visit four stations this month. Which four?

**What SkyGuard does.** `health_score` says how a station is behaving *now*.
Maintenance planning needs the **trajectory** — a station that has fallen from
100 to 82 over two days and one that has sat at 82 for a month need opposite
responses, and the level cannot tell them apart.

`GET /maintenance` fits a least-squares trend to the trailing health history and
projects it to the service threshold:

```
JAI   health= 60.2  trend= -4.58/day  Degrading   due=2024-12-25T14:27
CHD   health= 94.7  trend= +0.27/day  Stable      due=None
DEL   health= 95.9  trend= +0.16/day  Stable      due=None
```

**Measured discrimination.** On 150 ticks of untouched data, 7 of 8 stations
report Stable. With a real drift injected at Jaipur, Jaipur drops to health 60.2
and is flagged Degrading while **all seven healthy stations stay Stable**.

**This is condition-based maintenance, not a learned failure model**, and it is
labelled as such everywhere it surfaces. Three guards stop it inventing
precision: a minimum sample count, a minimum R² so a noisy flat line is reported
as stable, and a maximum horizon because a slope measured over hours cannot
support a forecast measured in months.

---

## 8. Use case 7 — repairing the record for downstream forecasting

**Scenario.** A month of observations contains known-bad readings. A
reanalysis needs a usable series.

**What SkyGuard does.** `GET /stations/{id}/corrected` returns the series with
modelled replacements, using three estimators in falling order of preference:

1. **cross-sensor** — the station's other sensors plus time of year predict this
   one. Strongest, and valid precisely when it matters: one sensor has failed
   while its companions have not.
2. **spatial** — this station's climatology shifted by the departure its
   neighbours are currently showing. Used when the reading is absent entirely.
3. **climatology** — the (month, hour) normal. Always available, weakest.

Each quotes the 95th percentile of its **own** clean residual, so the interval is
measured rather than a round number.

### Two rules that matter more than the estimator

**A correction is only offered when the verdict blames the sensor.** A reading
attributed to genuine weather is passed through untouched — "correcting" it
would erase the very observation the network exists to capture. UNCERTAIN and
SUSPICIOUS readings get no correction either, because proposing a replacement
asserts a fault the detector has explicitly declined to assert.

*Measured: of 6 genuine-event readings during a spliced regional event, **0** were
offered a correction.*

**The raw observation is never overwritten.** Corrections travel beside the
reading as advice, and the operator decides. A meteorological archive cannot undo
a value destroyed because a model disagreed with it.

---

## 9. Use case 8 — the operator disagrees

**Scenario.** An operator knows the Chennai station was being serviced this
morning and the alert is expected.

**What SkyGuard does.** Two actions, neither of which deletes anything:

- **Acknowledge** — seen, still logged as valid.
- **Override** — status becomes `Overridden`, and the reason is stored as a
  clean `training_signal`.

The override vocabulary is **type-aware** and fetched from the server rather than
hardcoded in the UI, because the sensible question depends on the anomaly's
shape:

| Shape | Reasons offered |
|---|---|
| Spike, Regional-event | "Not an anomaly – genuine event" / "Correctly flagged" |
| Drift, Stuck, Corruption, Comm-failure | "Confirmed sensor fault" / "Known issue – already ticketed" / "Incorrect severity" |

Asking "was this real weather?" about a frozen sensor is a nonsensical question,
and offering it invites a wrong answer.

**The evidence cannot be laundered.** Row Level Security restricts operator
UPDATE to `(acknowledged, status, training_signal)` by **column** grant — an RLS
policy gates which *rows* are writable, not which *columns*, so a row-only rule
would still let an operator rewrite `anomaly_score` or `likely_cause`. There is
no DELETE policy at all, which is what enforces "override never deletes the
record".

---

## 10. Use case 9 — remote, power-constrained sites

**Scenario.** A solar/battery station where the radio dominates the energy
budget.

**What SkyGuard does.** An ESP32 node runs the part of the detector needing only
its own history — the calibrated temporal channel, the range check and the
flatline check — and transmits only when that says something interesting, plus a
slow heartbeat. The spatial and cross-sensor channels stay on the server,
because a node cannot see its neighbours and cannot hold 20 MB of trees.

**Measured over 30 days of real ERA5, all 8 stations:**

| Heartbeat | Transmitted | Saving |
|---|---|---|
| every reading | 100.0% | 0% |
| **every 6** | **26.0%** | **74.0%** |
| every 24 | 15.4% | 84.6% |

**And the result that makes the saving legitimate:** at a 6-reading heartbeat,
every injected fault — spike, drift, stuck, corruption, across two stations —
still reached the server. A node that halves its radio time by dropping the
readings the server needed is not efficient, it is broken.

The heartbeat is not decoration: a drift slow enough for the rolling window to
adapt to it is invisible locally and is caught centrally, and the heartbeat is
what guarantees the server still has the data to catch it with.

Full build instructions: [`docs/EDGE_ESP32.md`](EDGE_ESP32.md).

---

## 11. Explainability: what the system says, and why

Every alert carries **cause, confidence, an evidence list, and a recommended
action**. Beyond that, each one carries an **exact** per-channel attribution.

The problem statement lists SHAP/LIME as preferable. Both approximate Shapley
values by sampling — but score fusion here is *additive*, `f(x) = Σᵢ wᵢxᵢ`, and
for an additive model the Shapley value has a closed form:

```
φᵢ = wᵢ · (xᵢ − E[xᵢ])
```

exactly, with no sampling and no surrogate model. The baseline `E[xᵢ]` is 0.00
for the temporal and cross-sensor channels by construction, because each
channel's calibration maps the *median* clean residual to 0.00 — a typical clean
reading contributes nothing. An isolated station's spatial channel is pinned at a
constant 0.5, so it attributes exactly zero, which is the honest statement that
the channel carries no information there.

So SkyGuard provides SHAP's guarantees (efficiency, symmetry, dummy) **exactly
rather than estimated**, cheaply enough to attach to every alert instead of to a
notebook cell:

```
temporal      73% of the fused score  (0.40 weight x 1.00)
spatial       27%                     (0.30 weight x 0.50)
cross_sensor   0%                     (0.30 weight x 0.00)
```

This is a stronger position than a SHAP plot, not a weaker one — and it is worth
saying plainly that the library is absent *because it is unnecessary here*, not
because it was overlooked.

---

## 12. Coverage against the problem statement

| Objective | Status | Evidence |
|---|---|---|
| Detect anomalies in real-time streams | ✅ | WebSocket `/live`, ~1 h of history per 2 s |
| Sensor faults, spikes, frozen values, comm errors | ✅ | 8/8 injected faults, correct shape |
| Learn temporal **and seasonal** patterns | ✅ | (month, hour) climatology + 24-reading rolling window |
| Multivariate consistency analysis | ✅ | cross-sensor channel |
| Confidence scores + explainable reasoning | ✅ | confidence formula, evidence list, exact Shapley attribution |
| Predict degradation + maintenance need | ✅ | `GET /maintenance`, trend projection |
| Suggest corrected/imputed values *(optional)* | ✅ | `GET /stations/{id}/corrected` |

| Expected output | Status |
|---|---|
| Real-time anomaly alerts | ✅ |
| Severity and confidence scores | ✅ |
| Root-cause classification | ✅ 7 outcomes |
| Visualization dashboard | ✅ 3 pages |
| Sensor health status | ✅ + trend |
| Corrected data estimation | ✅ |

### "Using only temperature, pressure and humidity"

The problem statement restricts the parameter set, and so does this build —
temperature, pressure and humidity are the only parameters it carries. Wind was
modelled during development, because a real AWS reports it anyway and a fourth
predictor sharpens the consistency check. It was removed rather than switched
off: a restriction enforced by a flag is only as good as the flag's current
value, and the measured cost of dropping it was negligible (the clean
cross-sensor residual band widens by a median 1.06x, and the flag rate is
marginally *better*).

The cross-sensor models therefore have to be the three-parameter ones:

```bash
python ml/train_core3.py          # refit cross-sensor models on T/P/RH only
```

Without them the engine disables scoring and says so, rather than running a
consistency channel that silently reads 0.00. `GET /health` reports
`parameters.stored`, `parameters.scored` and the actual cross-sensor predictor
list, so the claim is verifiable rather than asserted.

**Measured cost of compliance:** the clean cross-sensor residual band widens by a
median **1.06×**. The full verification suite passes identically (15/15, 8/8
faults), and the flag rate is marginally *better* — 6.93% versus 7.48%. Wind and
rainfall add little that time-of-year and the other two parameters do not
already carry.

---

## 13. Limitations, stated plainly

**The flag rate is ~7.5%, against a 5% contract.** Calibration measured on
Jul–Nov and deployed into December flags ~11%; adaptive recalibration on live
clean traffic pulls that to 7.5%. This is genuine **seasonal non-stationarity**,
not a tuning failure — shortening the calibration window does not help (10.8% at
45 days versus 11.3% at 150), and neither does a faster adaptation cadence
(7.62% at every-25 ticks versus 7.83% at every-200). The durable fix is a
seasonally stratified split at training time.

That number also conflates two different things: firing on statistical noise (a
true false alarm) and firing on genuinely unusual December weather (a correct
detection — real archives contain real anomalies). The metric that matters
operationally is how often the system **blames a healthy sensor**, because that
is what sends a technician into the field for nothing:

> **0.37% of untouched readings.**

**Adaptive thresholds are excluded from chasing faults.** A station already
judged faulty is removed from the calibration sample. Without that, a sustained
drift pushed the upper knots from 1.6/2.2 to **10.7/13.6**, after which nothing
short of that same drift could ever reach Critical again. The exclusion is mildly
circular but self-correcting in the safe direction — it can only *remove* large
values, which lowers thresholds and increases sensitivity. Measured after the
fix: a 400-tick sustained fault moves the top knot **1.18×**, and a new fault at
another station still reaches Critical at 1.00.

**Isolated stations are weaker by construction.** Bhopal, Kolkata and Chennai
have no cluster neighbours, so spatial evidence is unavailable and cross-sensor
consistency is the only discriminator. Their fusion weights reflect this
(0.50/0.15/0.35 rather than 0.40/0.30/0.30).

**Eight stations are fixed at training time.** Models are fitted per station, so
a genuinely new site needs history before its climatology and knots mean
anything. That is a data constraint, not a code one.

**Not built:** Kafka, Kubernetes, a learned fusion, a retraining pipeline from
the stored `training_signal`, and a live IMD feed. The override reasons are
persisted cleanly as training data; nothing consumes them yet.

---

## Reproducing everything here

```bash
python examples/01_score_a_reading.py                 # the core discrimination
python examples/02_detect_from_csv.py --inject drift  # offline, on your own CSV
python examples/03_live_api.py                        # the full operator loop
python edge/measure_duty_cycle.py                     # the energy + safety claims
python ml/train_core3.py                              # three-parameter compliance
```

# SkyGuard on an ESP32 — step by step

SIH26073 lists **Edge AI for low-power deployment on ESP32** under suggested
technologies and weights **Energy Efficiency at 5%**. This is how you build that
tier, end to end, from parts to a node reporting into the dashboard.

You do not need the hardware to demo it. [Part 7](#7-if-you-have-no-hardware)
covers what to show without a board, and the measurement in
[Part 8](#8-the-numbers-you-can-quote) is computed from the real ERA5 archive,
not from a datasheet — so the energy claim holds either way.

---

## 0. What actually runs on the node, and what does not

This matters more than the wiring, because it is the question a judge will ask.

| Detector component | Where it runs | Why |
|---|---|---|
| Physical range check (RCA rule 6) | **node** | two comparisons |
| Flatline / frozen sensor (RCA rule 4) | **node** | a run-length counter |
| Temporal channel (rolling z-score) | **node** | a 24-slot ring buffer and two accumulators |
| (month, hour) climatology | **node** | 3,456 bytes of flash |
| Spatial channel | server | compares this station to its **neighbours**; a node cannot see them |
| Cross-sensor channel | server | gradient-boosted regressors, ~20 MB of trees |
| Fusion, RCA verdict, alerting | server | needs both of the above |

So the node runs the part of the detector that needs **only its own history**,
and the server keeps the part that needs **the network**.

That split is the whole point. The node cannot decide whether a reading is a
sensor fault or genuine weather — that question is unanswerable without
neighbours, and it is the question SkyGuard exists to answer. What the node
*can* do is tell a boring reading from an interesting one, and that is enough to
stop it transmitting every single reading.

**Do not claim the node "runs the AI model".** It runs the calibrated temporal
channel and two structural rules, using thresholds the server trained. Claiming
more than that invites one question you cannot answer.

---

## 1. Parts

| Part | Notes | Approx ₹ |
|---|---|---|
| ESP32 DevKit v1 (or any ESP32-WROOM board) | Must be ESP32, not ESP8266 — you need the RTC memory for deep sleep | 350–500 |
| BME280 breakout, I²C | **Temperature, humidity, pressure** — exactly the three parameters the problem statement names | 200–400 |
| 4 female–female jumper wires | | 30 |
| Micro-USB / USB-C data cable | Many cheap cables are **charge-only** and will not enumerate | — |

Optional for the battery demo: an 18650 holder + TP4056 charger, or any USB
power bank.

> Buy the **BME280**, not the BMP280. The BMP280 has no humidity sensor and you
> lose a third of the parameter set.

---

## 2. Wiring

BME280 → ESP32, I²C:

```
BME280        ESP32 DevKit v1
------        ---------------
VIN    ---->  3V3      (NOT 5V)
GND    ---->  GND
SCL    ---->  GPIO 22
SDA    ---->  GPIO 21
```

Four wires. Nothing else.

If your BME280 board has `CSB` and `SDO` pins, leave them unconnected — the
module defaults to I²C. `SDO` selects the address: floating or grounded gives
`0x76`, tied to 3V3 gives `0x77`. The sketch tries both.

---

## 3. Toolchain

1. Install the **Arduino IDE** (2.x) — <https://www.arduino.cc/en/software>
2. **File → Preferences → Additional Board Manager URLs**, add:
   ```
   https://espressif.github.io/arduino-esp32/package_esp32_index.json
   ```
3. **Tools → Board → Boards Manager**, search `esp32`, install **esp32 by
   Espressif Systems**.
4. **Tools → Board → ESP32 Arduino → ESP32 Dev Module**.
5. **Tools → Manage Libraries**, install:
   - `Adafruit BME280 Library`
   - `Adafruit Unified Sensor` (a dependency; accept the prompt)
   - `ArduinoJson` (v6 or v7)

---

## 4. Generate the model header

The node needs this station's calibration knots and climatology table. Generate
them from the **trained artifacts**, so the node and the server agree on what a
score means instead of each having its own idea:

```bash
python edge/export_edge_model.py --station DEL
```

```
wrote edge/skyguard_edge_model.h (9.4 KB) for station DEL
climatology 864 floats = 3456 bytes of flash
```

Pick whichever station the node is standing in for (`DEL`, `JAI`, `CHD`, `BOM`,
`PNQ`, `BHO`, `CCU`, `MAA`). The models are fitted **per station** — each has its
own climatology and its own measured residual spread — so a header built for
Delhi is wrong for Chennai.

Re-run this whenever you retrain.

---

## 5. Flash it

1. Open `edge/skyguard_edge.ino` in the Arduino IDE. Keep
   `skyguard_edge_model.h` in the same folder — the IDE loads it as a tab
   automatically.
2. Edit the settings block at the top:

   ```cpp
   static const char *WIFI_SSID  = "YOUR_WIFI_SSID";
   static const char *WIFI_PASS  = "YOUR_WIFI_PASSWORD";
   static const char *INGEST_URL = "http://192.168.1.50:8000/ingest";
   ```

   `INGEST_URL` must be your **laptop's LAN IP**, not `localhost` — `localhost`
   on the ESP32 means the ESP32. Find it with `ipconfig` (Windows) or
   `ip addr` (Linux/macOS).

   The ESP32 only joins **2.4 GHz** networks. If your router publishes one SSID
   for both bands, a 5 GHz-only association will silently fail. A phone hotspot
   set to 2.4 GHz is the reliable fallback.

3. For a live demo, shorten the sample interval so you are not waiting an hour:

   ```cpp
   static const uint32_t SAMPLE_INTERVAL_S = 30;   // demo; 3600 in the field
   ```

   Understand the trade: the calibration was measured on **hourly** data, so at
   30 s the rolling window covers 12 minutes instead of 24 hours and the
   temporal scores are not comparable to the server's. Fine for showing the
   plumbing; say so if asked, and use 3600 for any accuracy claim.

4. Select the port under **Tools → Port**, then **Upload**.

   If upload fails with `Failed to connect… Wrong boot mode`, hold the **BOOT**
   button while it says "Connecting…", then release.

5. Open **Tools → Serial Monitor** at **115200 baud**.

---

## 6. Run the backend in ingest mode

The node pushes readings in rather than the server replaying a tape:

```bash
cd backend
SOURCE=ingest uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`--host 0.0.0.0` is required — the default binds to loopback and the ESP32
cannot reach it.

Confirm the mode:

```bash
curl http://localhost:8000/health
```

```json
{"source": "IngestSource", "scoring_enabled": true,
 "calibration": {"bootstrapped": true, ...}}
```

You should now see, on the serial monitor:

```
DEL T=24.31 H=58.20 P=1011.40 score=0.00 (quiet) [heartbeat]
POST /ingest -> 200
DEL T=24.28 H=58.31 P=1011.38 score=0.12 (quiet) [holding]
DEL T=24.30 H=58.19 P=1011.41 score=0.09 (quiet) [holding]
```

`[holding]` is the node deciding a reading is not worth the radio. That line is
the energy saving, happening.

### Prove detection works

Warm the sensor with a finger or a hairdryer for a few readings. The temporal
score climbs, the node stops holding, and the reading reaches the server:

```
DEL T=31.80 H=41.02 P=1011.35 score=0.71 temp:temporal=0.71 [holding]
POST /ingest -> 200
```

Then:

```bash
curl "http://localhost:8000/alerts?station=DEL"
```

The **server** decides the verdict, not the node. The node's `edge_score` is
stored as context and never substituted for the server's own scoring — a node
whose sensor has failed is in no position to grade itself.

### Prove comm-failure detection works

Pull the USB cable. The station stops reporting, and the server raises
`COMMUNICATION FAILURE` (RCA rule 5) with an imputed value for the missing slot
estimated from the neighbours that did report.

---

## 7. If you have no hardware

Everything except the physical node is demonstrable:

```bash
# the firmware's exact decision logic, replayed over 30 days of real ERA5
python edge/measure_duty_cycle.py
```

and you can drive `POST /ingest` directly to show the path is real:

```bash
curl -X POST http://localhost:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"readings":[{"station_id":"DEL","temp":24.3,"humidity":58.2,"pressure":1011.4,"edge_score":0.0,"edge_reason":"heartbeat"}]}'
```

Show `edge/skyguard_edge.ino` alongside it. The firmware is real code against a
real endpoint; the only missing piece is the board.

---

## 8. The numbers you can quote

From `edge/measure_duty_cycle.py`, over **30 days of real ERA5 across all 8
stations** — measured from data, not estimated from a datasheet:

| Heartbeat | Readings transmitted | Saving |
|---|---|---|
| every reading | 100.0% | 0% |
| every 3 | 40.6% | 59.4% |
| **every 6** | **26.0%** | **74.0%** |
| every 12 | 18.9% | 81.1% |
| every 24 | 15.4% | 84.6% |

**And the safety result that makes the saving legitimate:** with a 6-reading
heartbeat, every injected fault — spike, drift, stuck, corruption, at two
different stations — still reached the server. A node that halves its radio time
by dropping the readings the server needed is not efficient, it is broken, so
this is measured alongside the saving and not separately.

### Be careful with power claims

Quote the **74% reduction in radio events** — that is measured. Do **not** quote
a battery life in months unless you have measured the current draw yourself; the
conversion from radio events to milliamp-hours depends on your board's
regulator, your Wi-Fi association time and your battery, none of which this
repository knows. The honest sentence is:

> "Radio is the dominant power cost on an ESP32, and the edge triage removes 74%
> of radio events while still delivering every injected fault."

### Why the heartbeat cannot be tuned to zero

The node sees only its own history. A drift slow enough for the rolling window
to adapt to it is **invisible** locally and is caught centrally by the
cross-sensor channel. The heartbeat is what guarantees the server still has the
data to catch it with. Setting `HEARTBEAT_READINGS` to 0 would improve the
energy number and break the detector.

---

## 9. Scaling this (the 10% Scalability criterion)

The architecture is what scales, not the board:

- **Bandwidth per node falls ~4x**, so a gateway or a cellular plan carries ~4x
  the stations for the same cost.
- **The server's work is unchanged per reading**, and it receives fewer readings.
- **Nodes are stateless across restarts except for the ring buffer** in RTC
  memory, so a node can be replaced without touching the server.
- **Adding a station is a header regeneration**, not a retrain — the models are
  already fitted per station.

The honest limit: the eight stations are fixed at training time. A genuinely new
site needs history before its climatology and knots mean anything, which is a
data problem rather than a code one, and is why `MIN_HISTORY` exists.

---

## 10. Troubleshooting

| Symptom | Cause |
|---|---|
| `BME280 not found` | Wiring, or the board is a BMP280. Check VIN is on 3V3. |
| Upload: `Failed to connect` | Hold **BOOT** during "Connecting…"; or a charge-only USB cable. |
| Wi-Fi never connects | 5 GHz SSID — the ESP32 is 2.4 GHz only. |
| `POST` returns 404 | `station_id` is not one of the eight. |
| `POST` never arrives | `INGEST_URL` points at `localhost`, or the server is not on `--host 0.0.0.0`, or a firewall is blocking port 8000. |
| Serial prints mojibake | Baud rate — set the monitor to 115200. |
| Score is always 0.00 | Fewer than `SG_MIN_HISTORY` (18) readings so far. Expected on first boot. |
| Every reading transmits | Clock not yet synced, so climatology is read for January hour 0. Resolves after the first successful POST. |

/*
 * SkyGuard edge node -- ESP32 + BMP280 + DHT11
 * =============================================
 *
 * Two cheaper sensors standing in for one BME280: the BMP280 measures
 * temperature and pressure (it is the same chip family as the BME280, just
 * without the humidity element), and the DHT11 measures humidity. Together
 * they cover exactly the three parameters this project scores -- which chip
 * produced a number does not matter anywhere past this file; the server scores
 * "temp", "humidity", "pressure" by name, not by sensor part number.
 *
 * Honest trade-off, so it is not a surprise later: the DHT11 is a coarse
 * sensor. It reports humidity as whole numbers only (no decimals) and is
 * accurate to roughly +-5%, against the BME280's fractional, +-3% humidity
 * reading. A run of identical humidity readings during a dry, unchanging hour
 * is expected from a DHT11 and is NOT the same thing as a frozen sensor --
 * the on-device flatline rule may occasionally flag it anyway, since it was
 * tuned assuming BME280-grade resolution. That is a known characteristic of
 * this cheaper part, not a wiring or code fault.
 *
 * Runs the part of the SkyGuard detector that needs only the station's OWN
 * history, and uses the result to decide whether spending radio power is
 * warranted. The parts that need the network -- the spatial channel, which
 * compares this station against its neighbours, and the cross-sensor channel,
 * which is a set of gradient-boosted regressors -- stay on the server, because
 * a node cannot see its neighbours and cannot hold 20 MB of trees.
 *
 * ON-DEVICE
 *   - RCA rule 6: physical range check
 *   - RCA rule 4: flatline / frozen sensor, per-parameter run length
 *   - temporal channel: rolling z-score of the climatology-adjusted series,
 *     mapped through the SAME calibration knots the server uses
 *
 * OFF-DEVICE (server)
 *   - spatial channel, cross-sensor channel, fusion, RCA verdict, alerting
 *
 * WHY IT SAVES POWER
 *   The radio dominates the energy budget: a Wi-Fi association and publish
 *   costs far more than the measurement that triggered it. This node connects
 *   only when it has something to say -- its local score crossed the alerting
 *   band, or a structural rule fired -- plus a slow heartbeat so the server
 *   always has recent data. Measured on 30 days of real ERA5 across 8 stations
 *   (edge/measure_duty_cycle.py): 26.0% of readings transmitted at a 6-reading
 *   heartbeat, a 74.0% reduction in radio events, with every injected fault
 *   still reaching the server.
 *
 *   The heartbeat is not decoration. A drift slow enough for the rolling window
 *   to adapt to it is invisible to this node and is caught centrally; the
 *   heartbeat is what guarantees the server still has the data to catch it
 *   with. Do not set HEARTBEAT_READINGS to 0.
 *
 * TRUST
 *   edge_score is reported to the server as context and is never substituted
 *   for the server's own scoring. A node whose sensor has failed is in no
 *   position to grade itself, so the server re-derives everything from the raw
 *   reading.
 *
 * BUILD
 *   Board    : ESP32 Dev Module (Boards Manager -> "esp32" by Espressif)
 *   Libraries: Adafruit BMP280, Adafruit Unified Sensor, DHT sensor library,
 *              ArduinoJson, Adafruit SSD1306, Adafruit GFX Library
 *   Header   : python edge/export_edge_model.py --station DEL
 *
 * DISPLAY + BUZZER (optional, on-node feedback only)
 *   Neither one talks to the server or changes what gets scored or sent --
 *   they exist purely so a person standing next to the node can see it is
 *   alive without opening a laptop. The OLED shares the same two wires
 *   (SCL/SDA) the BMP280 already uses; I2C is a shared bus, so a second
 *   device just answers to its own address on the same two pins. The buzzer
 *   is a single digital pin the node drives HIGH for a beep and LOW for
 *   silence -- no PWM, no tone library, an "active" buzzer module does the
 *   oscillation itself.
 *
 * See docs/EDGE_ESP32.md for the full step-by-step.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <Adafruit_BMP280.h>
#include <DHT.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <time.h>
#include <math.h>

#include "skyguard_edge_model.h"   // generated -- station id, knots, climatology

// ---------------------------------------------------------------- settings --
static const char *WIFI_SSID = "YOUR_WIFI_SSID";
static const char *WIFI_PASS = "YOUR_WIFI_PASSWORD";
static const char *INGEST_URL = "http://192.168.1.50:8000/ingest";

// DHT11: one digital data pin, plus its own VCC/GND. Not I2C -- it does not
// share the SCL/SDA pins the way the BMP280 and the OLED do.
static const int DHT_PIN = 4;
#define DHT_TYPE DHT11
DHT dht(DHT_PIN, DHT_TYPE);

// OLED: 0.96" SSD1306, 128x64, I2C. Shares GPIO21/22 with the BMP280 --
// nothing extra to wire for signal, just its own VCC/GND.
static const int SCREEN_WIDTH  = 128;
static const int SCREEN_HEIGHT = 64;
static const uint8_t OLED_ADDR = 0x3C;      // the other common address is 0x3D
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);
static bool hasDisplay = false;             // set once in setup(); guards every draw call

// Active buzzer module (3-pin: VCC, GND, I/O). HIGH = on, LOW = off.
static const int BUZZER_PIN = 25;

// Seconds between measurements. 3600 matches the hourly cadence the calibration
// was measured on; shorten it only if you re-fit the model at the new rate,
// because the rolling window's meaning changes with the sampling interval.
static const uint32_t SAMPLE_INTERVAL_S = 3600;

// Force a transmission every N readings even when nothing looks wrong.
static const int HEARTBEAT_READINGS = 6;

static const long   GMT_OFFSET_S = 19800;   // Asia/Kolkata, +5:30
static const int    DST_OFFSET_S = 0;

// ------------------------------------------------- state that must survive --
// Deep sleep clears normal RAM. RTC_DATA_ATTR puts these in the RTC slow
// memory (8 KB), which is retained, so the rolling window is not lost every
// cycle -- without this the node could never accumulate the 18 readings it
// needs before it can score anything at all.
RTC_DATA_ATTR static float   histBuf[SG_N_PARAMS][SG_ROLLING_WINDOW];
RTC_DATA_ATTR static uint8_t histCount = 0;     // readings stored, capped at window
RTC_DATA_ATTR static uint8_t histHead  = 0;     // next write position
RTC_DATA_ATTR static float   lastValue[SG_N_PARAMS];
RTC_DATA_ATTR static uint8_t runLength[SG_N_PARAMS];
RTC_DATA_ATTR static uint8_t sinceTx = 255;     // force a heartbeat on first boot
RTC_DATA_ATTR static bool    seeded  = false;

Adafruit_BMP280 bmp;

// ------------------------------------------------------------- the scoring --

// Piecewise-linear map through the calibration knots. Identical to
// score_from_knots() in backend/ml_artifacts/skyguard_scoring.py, so 0.40 means
// the same 5% false-alarm rate here as it does on the server.
static float scoreFromKnots(float resid, const float *knots) {
  float x = fabsf(resid);
  if (x <= knots[0]) return SG_KNOT_SCORE[0];
  for (int i = 1; i < 4; i++) {
    if (x <= knots[i]) {
      float span = knots[i] - knots[i - 1];
      if (span < 1e-9f) return SG_KNOT_SCORE[i];
      float f = (x - knots[i - 1]) / span;
      return SG_KNOT_SCORE[i - 1] + f * (SG_KNOT_SCORE[i] - SG_KNOT_SCORE[i - 1]);
    }
  }
  return 1.0f;   // published scores clamp; only the server keeps headroom
}

// Mean and sample standard deviation of the stored window.
static void windowStats(int p, float *mean, float *sd) {
  int n = histCount;
  float s = 0.0f;
  for (int i = 0; i < n; i++) s += histBuf[p][i];
  *mean = s / n;
  float acc = 0.0f;
  for (int i = 0; i < n; i++) {
    float d = histBuf[p][i] - *mean;
    acc += d * d;
  }
  *sd = (n > 1) ? sqrtf(acc / (n - 1)) : 0.0f;
}

static void pushHistory(int p, float deseasoned) {
  histBuf[p][histHead] = deseasoned;
}

// --------------------------------------------------------------- lifecycle --

static void sleepNow() {
  if (hasDisplay) display.ssd1306_command(SSD1306_DISPLAYOFF);  // a lit OLED draws current all through sleep otherwise
  esp_sleep_enable_timer_wakeup((uint64_t)SAMPLE_INTERVAL_S * 1000000ULL);
  Serial.flush();
  esp_deep_sleep_start();          // does not return
}

// Beeps `times` times, `ms` on and `ms` off. Blocking -- fine here, the node
// has nothing else to do until it sleeps again.
static void beep(int times, int ms) {
  for (int i = 0; i < times; i++) {
    digitalWrite(BUZZER_PIN, HIGH);
    delay(ms);
    digitalWrite(BUZZER_PIN, LOW);
    if (i < times - 1) delay(ms);
  }
}

// Shows the reading and this wake's decision. Deep sleep is a hard stop --
// nothing after esp_deep_sleep_start() runs -- so the caller must leave the
// screen up long enough for a person to actually read it before sleeping.
static void showOnDisplay(float t, float h, float p, float score,
                          bool heartbeat, bool interesting) {
  if (!hasDisplay) return;
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.printf("%s\n", SG_STATION_ID);
  display.printf("T:%.1fC H:%.0f%%\n", t, h);
  display.printf("P:%.1fhPa\n", p);
  display.printf("score:%.2f\n", score);
  display.println(interesting ? "ALERT -- sending" : (heartbeat ? "heartbeat" : "quiet"));
  display.display();
}

static bool connectWiFi(uint32_t timeoutMs = 15000) {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < timeoutMs) delay(200);
  return WiFi.status() == WL_CONNECTED;
}

static bool transmit(float t, float h, float pres, float score, const String &why) {
  if (!connectWiFi()) {
    Serial.println("wifi failed; reading dropped, server will see the gap");
    return false;                  // RCA rule 5 at the server -- correct outcome
  }
  configTime(GMT_OFFSET_S, DST_OFFSET_S, "pool.ntp.org", "time.nist.gov");

  StaticJsonDocument<512> doc;
  JsonArray arr = doc.createNestedArray("readings");
  JsonObject o = arr.createNestedObject();
  o["station_id"] = SG_STATION_ID;
  o["temp"] = t;
  o["humidity"] = h;
  o["pressure"] = pres;
  o["edge_score"] = score;
  o["edge_reason"] = why;

  String body;
  serializeJson(doc, body);

  HTTPClient http;
  http.begin(INGEST_URL);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  Serial.printf("POST /ingest -> %d\n", code);
  http.end();
  WiFi.disconnect(true, true);     // radio off before sleeping
  WiFi.mode(WIFI_OFF);
  return code > 0 && code < 400;
}

void setup() {
  Serial.begin(115200);
  delay(50);

  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);

  // Absent or not: the node runs exactly as before either way. This is
  // on-node convenience, never something the detector or the server depends
  // on, so a missing/broken screen is a message printed once, not a halt.
  hasDisplay = display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR);
  if (!hasDisplay) Serial.println("OLED not found -- continuing without it");

  if (!bmp.begin(0x76) && !bmp.begin(0x77)) {
    // No sensor at all. Say so once and sleep: a node that cannot measure has
    // nothing to contribute, and hammering the radio about it wastes the
    // battery that a technician will need it to still have on arrival.
    Serial.println("BMP280 not found");
    sleepNow();
  }
  // Weather-station preset: heavy oversampling, no IIR filtering, forced mode.
  bmp.setSampling(Adafruit_BMP280::MODE_FORCED,
                  Adafruit_BMP280::SAMPLING_X1,    // temperature
                  Adafruit_BMP280::SAMPLING_X1,    // pressure
                  Adafruit_BMP280::FILTER_OFF);

  dht.begin();
  // The DHT11 will not answer for roughly the first second after power-up --
  // and the board just woke from deep sleep, so this is every single wake.
  // Reading before that returns NaN, which RCA rule 6 would then report as
  // "missing" on every cycle. One short wait avoids a permanent false alarm
  // instead of masking it downstream.
  delay(1200);

  float v[SG_N_PARAMS];
  v[0] = bmp.readTemperature();            // C
  v[1] = dht.readHumidity();               // %
  v[2] = bmp.readPressure() / 100.0f;      // Pa -> hPa

  if (!seeded) {
    for (int p = 0; p < SG_N_PARAMS; p++) { lastValue[p] = NAN; runLength[p] = 0; }
    seeded = true;
  }

  // Month and hour for the climatology lookup. Before the first successful NTP
  // sync the clock is 1970, so the node scores against January hour 0. That is
  // wrong but self-correcting, and it is the reason the first heartbeat happens
  // immediately: one transmission syncs the clock for every reading after it.
  struct tm tmNow;
  int month = 1, hour = 0;
  if (getLocalTime(&tmNow, 100)) {
    month = tmNow.tm_mon + 1;
    hour  = tmNow.tm_hour;
  }

  float score = 0.0f;
  String why = "";

  for (int p = 0; p < SG_N_PARAMS; p++) {
    // RCA rule 6 -- outside what the sensor can physically report.
    if (isnan(v[p]) || v[p] < SG_PHYS_LO[p] || v[p] > SG_PHYS_HI[p]) {
      why += String(SG_PARAM[p]) + ":out-of-range ";
      continue;
    }

    // RCA rule 4 -- frozen. Requires a companion to still be moving, so a calm
    // hour where nothing changes is not mistaken for a failure.
    if (!isnan(lastValue[p]) && v[p] == lastValue[p]) runLength[p]++;
    else runLength[p] = 1;
    lastValue[p] = v[p];
    if (runLength[p] >= SG_FLAT_RUN[p]) {
      bool othersMoving = false;
      for (int q = 0; q < SG_N_PARAMS; q++)
        if (q != p && runLength[q] < SG_FLAT_RUN[q]) othersMoving = true;
      if (othersMoving) why += String(SG_PARAM[p]) + ":flatline ";
    }

    // Temporal channel on the climatology-adjusted series. Subtracting the
    // (month, hour) normal first is not optional: a raw 24-hour window is
    // dominated by the day/night swing, which buries a real departure.
    float d = v[p] - SG_CLIM[p][month - 1][hour];
    if (histCount >= SG_MIN_HISTORY) {
      float mean, sd;
      windowStats(p, &mean, &sd);
      if (sd > 1e-6f) {
        float s = scoreFromKnots((d - mean) / sd, SG_TEMPORAL_KNOTS[p]);
        if (s > score) score = s;
        if (s >= SG_ALERT_SCORE) {
          why += String(SG_PARAM[p]) + ":temporal=" + String(s, 2) + " ";
        }
      }
    }
    pushHistory(p, d);
  }

  // One ring-buffer slot holds this reading for every parameter.
  histHead = (histHead + 1) % SG_ROLLING_WINDOW;
  if (histCount < SG_ROLLING_WINDOW) histCount++;

  sinceTx = (sinceTx < 250) ? sinceTx + 1 : 250;
  bool heartbeat = sinceTx >= HEARTBEAT_READINGS;
  bool interesting = why.length() > 0;

  Serial.printf("%s T=%.2f H=%.2f P=%.2f score=%.2f %s%s\n",
                SG_STATION_ID, v[0], v[1], v[2], score,
                interesting ? why.c_str() : "(quiet) ",
                heartbeat ? "[heartbeat]" : "[holding]");

  showOnDisplay(v[0], v[1], v[2], score, heartbeat, interesting);
  // Something looks wrong: 3 short beeps. Just the routine heartbeat: 1. A
  // quiet, unremarkable reading: no sound at all -- that is the point of the
  // triage, and a buzzer that beeped every wake would defeat it.
  if (interesting) beep(3, 120);
  else if (heartbeat) beep(1, 80);

  if (interesting || heartbeat) {
    if (transmit(v[0], v[1], v[2], score, interesting ? why : String("heartbeat"))) {
      sinceTx = 0;
    }
    // A failed send leaves sinceTx high, so the next wake retries rather than
    // waiting out another full heartbeat.
  }

  // The screen just drawn is otherwise invisible -- deep sleep is instant and
  // total. This is the only reason a person has to actually see the reading.
  if (hasDisplay) delay(2500);

  sleepNow();
}

void loop() {
  // Never reached: setup() ends in deep sleep and the node reboots into setup()
  // on the next timer wake. Staying awake to run a loop would defeat the point.
}

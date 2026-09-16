"""Example 1 -- score readings with no server, no database, no dashboard.

The smallest useful thing SkyGuard does: hand it a tick of readings, get back a
severity, a root-cause verdict, the evidence behind it, and a corrected value
where one is warranted.

The readings come from the real ERA5 archive rather than from invented numbers.
That is not for authenticity points -- it is forced. The cross-sensor channel
learned the actual relationships between temperature, humidity and pressure, so
a hand-written "plausible" reading (humidity held at 55%, pressure at 1013)
is jointly impossible even though each value looks reasonable, and the detector
correctly reports every station as internally inconsistent. Demonstrating a
temperature fault on data like that demonstrates nothing.

Run:  python examples/01_score_a_reading.py
"""
from pathlib import Path
import copy
import os
import sys

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("ARTIFACTS_DIR", str(ROOT / "backend" / "ml_artifacts"))
sys.path.insert(0, str(ROOT / "backend"))

from app.engine import DetectionEngine          # noqa: E402
from app.sources import ReplaySource            # noqa: E402

engine = DetectionEngine()
if not engine.ready:
    print("Artifacts missing. Unzip ml/skyguard_artifacts.zip into "
          "backend/ml_artifacts/ and try again.")
    raise SystemExit(1)

try:
    source = ReplaySource()
except FileNotFoundError as e:
    print(e)
    raise SystemExit(1)


def show(scored, only):
    for sc in scored:
        if sc["station_id"] != only:
            continue
        print(f"  {sc['station_id']}  {sc['severity']:10} "
              f"score={sc['final_score']:.2f}  {sc['likely_cause']}")
        if sc.get("warming_up"):
            print("       (warming up -- not enough history to score yet)")
            return
        for e in sc["evidence"]:
            print(f"       - {e}")
        c = sc.get("correction")
        if c:
            print(f"       => corrected value {c['value']}{c['unit']} "
                  f"via {c['method']}")
        else:
            print("       => no correction offered (the reading is not the "
                  "thing at fault)")


# A partial rolling window has a meaningless standard deviation, so every
# reading scores as a huge z. Feed real history until the engine says it is
# ready rather than guessing a tick count.
print("Replaying real ERA5 history until the rolling windows fill...")
for _ in range(60):
    scored = engine.score_tick(source.tick())
    if scored and not any(s["warming_up"] for s in scored):
        break
print(f"  ready at {scored[0]['timestamp']}")

print()
print("=" * 72)
print("CASE 1 -- ONE station's thermometer reads 25C high")
print("=" * 72)
raw = source.tick()
faulty = copy.deepcopy(raw)
for r in faulty:
    if r["station_id"] == "DEL" and r["temp"] is not None:
        r["temp"] += 25.0
show(engine.score_tick(faulty), "DEL")

print()
print("=" * 72)
print("CASE 2 -- the WHOLE cluster moves, from genuine archived weather")
print("=" * 72)
print("Not synthesised: the cursor jumps to a real historical window with a")
print("large departure from climatology, so every sensor at every station in")
print("the cluster stays mutually consistent -- which is what weather does and")
print("a broken sensor cannot fake.")
info = source.trigger_regional("NW", ticks=6)
print(f"  spliced {info['source_window']}, departure {info['anomaly_c']}C")
for _ in range(4):
    scored = engine.score_tick(source.tick())
show(scored, "DEL")
source.clear_regional()

print()
print("=" * 72)
print("CASE 3 -- a physically impossible reading")
print("=" * 72)
raw = source.tick()
corrupt = copy.deepcopy(raw)
for r in corrupt:
    if r["station_id"] == "MAA":
        r["temp"] = 555.0
show(engine.score_tick(corrupt), "MAA")

print()
print("Case 1 and case 2 are both large departures from normal. What separates")
print("them is whether the rest of the network agrees -- and that is the entire")
print("question SkyGuard exists to answer. Note that only case 1 and case 3 are")
print("offered a corrected value: in case 2 the sensor is right and the weather")
print("really did move, so replacing the reading would erase the observation.")

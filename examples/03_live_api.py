"""Example 3 -- drive the running SkyGuard server: REST + live WebSocket.

Walks the full operator loop against a live backend: read the network state,
break a sensor from the Simulator API, watch the alert arrive on the WebSocket,
then acknowledge and override it the way the Reports page does.

Uses only the standard library, so there is nothing to install beyond what the
backend already needs.

START THE SERVER FIRST
    cd backend
    uvicorn app.main:app --reload

THEN
    python examples/03_live_api.py
    python examples/03_live_api.py --base http://localhost:8000 --station BHO
"""
from urllib.error import HTTPError, URLError
import argparse
import asyncio
import json
import sys
import urllib.request

# The override vocabulary contains an en dash ("Not an anomaly - genuine event"
# uses U+2013). On a Windows console defaulting to cp1252 that raises or prints
# mojibake, which makes a working system look broken.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_BASE = "http://127.0.0.1:8000"


def call(base, path, body=None, method=None):
    url = base + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method or ("POST" if data else "GET"),
        headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        ctype = r.headers.get("Content-Type", "")
        return raw.decode() if "csv" in ctype else json.loads(raw)


async def watch(base, station, seconds=25):
    """Listen on /live and report the first alerting tick for `station`.

    The dashboard is fed entirely from this socket -- the REST endpoints exist
    for history and operator actions, not for the live view.
    """
    try:
        import websockets
    except ImportError:
        print("  (websockets not installed -- skipping the live feed section)")
        return None
    ws_url = base.replace("http://", "ws://").replace("https://", "wss://") + "/live"
    seen = None
    try:
        async with websockets.connect(ws_url) as ws:
            loop = asyncio.get_running_loop()
            end = loop.time() + seconds
            while loop.time() < end:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                except asyncio.TimeoutError:
                    continue
                if msg.get("type") != "tick":
                    continue
                for s in msg["stations"]:
                    if s["station_id"] == station and s["severity"] != "Normal":
                        seen = s
                        return seen
    except Exception as e:                       # noqa: BLE001
        print(f"  (live feed unavailable: {type(e).__name__}: {e})")
    return seen


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--station", default="DEL")
    ap.add_argument("--kind", default="drift",
                    choices=["spike", "drift", "stuck", "corruption",
                             "comm-failure", "missing"])
    args = ap.parse_args()
    base, station = args.base.rstrip("/"), args.station

    print("=" * 70)
    print("1. IS THE SYSTEM HEALTHY, AND ARE ITS BADGES TRUSTWORTHY?")
    print("=" * 70)
    try:
        h = call(base, "/health")
    except (URLError, HTTPError) as e:
        print(f"cannot reach {base} ({e}).")
        print("Start it first:  cd backend && uvicorn app.main:app --reload")
        return 1
    cal = h["calibration"]
    print(f"  source={h['source']}  ticks={h['ticks']}  scoring={h['scoring_enabled']}")
    print(f"  parameters scored: {h['parameters']['scored']}"
          f"{'  (CORE_ONLY)' if h['parameters']['core_only'] else ''}")
    # Without calibration the severity bands over-report about fivefold, so this
    # is the first thing worth checking, not an afterthought.
    print(f"  calibration bootstrapped={cal['bootstrapped']} "
          f"adapted={cal['adapted_to_live_data']} samples={cal['samples']}")
    if not cal["bootstrapped"]:
        print("  WARNING: bands are uncalibrated -- treat severities as indicative")

    print()
    print("=" * 70)
    print("2. NETWORK STATE")
    print("=" * 70)
    for s in call(base, "/stations"):
        print(f"  {s['station_id']:5} {s['name']:12} health={s['health_score']:5.1f} "
              f"quality={s['data_quality']:5.1f}%  {s['severity']:10} "
              f"{s['degradation_state']}")

    print()
    print("=" * 70)
    print(f"3. BREAK {station}: inject a {args.kind} on temperature")
    print("=" * 70)
    info = call(base, "/simulator/inject",
                {"kind": args.kind, "station_id": station, "param": "temp",
                 "duration_ticks": 25})
    print(f"  injected: {info}")
    print("  the injector runs BEFORE validation and scoring, so the detector")
    print("  has no way to know this reading was tampered with")

    print()
    print("  watching /live for the station to go non-Normal...")
    hit = await watch(base, station)
    if hit:
        print(f"  {hit['station_id']} -> {hit['severity']} "
              f"score={hit['final_score']:.2f} {hit['likely_cause']}")
        for e in hit.get("evidence", [])[:3]:
            print(f"    - {e}")
        if hit.get("correction"):
            c = hit["correction"]
            print(f"    corrected estimate: {c['value']}{c['unit']} via {c['method']}")
    else:
        print("  no alerting tick observed in the window (try a longer duration)")

    print()
    print("=" * 70)
    print("4. WHAT THE OPERATOR SEES, AND WHAT THEY CAN DO ABOUT IT")
    print("=" * 70)
    alerts = call(base, f"/alerts?station={station}&limit=5")
    if not alerts:
        print("  no alerts yet -- the writer runs off the critical path, so give")
        print("  it a moment and re-run")
        call(base, "/simulator/reset", {})
        return 0
    a = alerts[0]
    print(f"  #{a['alert_id']}  {a['severity']}  {a['alert_type']}  {a['likely_cause']}")
    print(f"  observed={a['observed_value']}  expected={a['expected_range']}  "
          f"corrected={a['corrected_value']} ({a['correction_method']})")
    print(f"  confidence={a['confidence']}  priority={a.get('priority')}")
    for c in a.get("contributions", [])[:3]:
        print(f"    {c['channel']:13} {c['share']:5.0%} of the fused score")
    print(f"  action: {a['recommended_action']}")

    # The override vocabulary is asked of the server rather than hardcoded,
    # because it depends on the alert's SHAPE: "was this real weather?" is a
    # sensible question for a spike and a nonsensical one for a frozen sensor.
    opts = call(base, f"/alerts/{a['alert_id']}/override-options")
    print(f"  override options ({opts['kind']}): {opts['reasons']}")

    call(base, f"/alerts/{a['alert_id']}/acknowledge", {})
    print("  acknowledged")

    reason = opts["reasons"][0]
    call(base, f"/alerts/{a['alert_id']}/override", {"reason": reason})
    print(f"  overridden as {reason!r}")

    # Re-read THIS alert, not whatever is newest. The feed is sorted by
    # confidence x severity and a live station keeps producing rows, so taking
    # [0] again reports on a different alert entirely.
    after = next((x for x in call(base, f"/alerts?station={station}&limit=50")
                  if x["alert_id"] == a["alert_id"]), None)
    if after is None:
        print("  (alert no longer in the returned page)")
        call(base, "/simulator/reset", {})
        return 0
    print(f"  status now {after['status']}, training_signal={after['training_signal']!r}")
    # The record is never deleted and the evidence is never rewritten -- an
    # override is an operator's judgement recorded beside the finding, not a way
    # to make the finding go away.
    print(f"  score and cause preserved: {after['anomaly_score']} / {after['likely_cause']}")

    print()
    print("=" * 70)
    print("5. PREDICTED MAINTENANCE + EXPORT")
    print("=" * 70)
    # Every station, not the top few. The report is sorted by urgency, so a
    # truncated view is all "Degrading" and reads as though the whole network is
    # failing -- the same misreading the dashboard's auto-resolution exists to
    # prevent.
    rows = call(base, "/maintenance")
    for m in rows:
        print(f"  {m['station_id']:5} health={m['health_score']:5.1f} "
              f"{m['degradation_state']:12} trend={m['health_trend_per_day']}/day "
              f"due={str(m['predicted_maintenance_at'])[:16]}")
    stable = sum(1 for m in rows if m["degradation_state"] == "Stable")
    print(f"  -> {stable}/{len(rows)} stable; the rest are the dispatch queue")
    csv_text = call(base, "/alerts/export")
    print(f"  CSV export: {len(csv_text.splitlines())} lines, "
          f"{len(csv_text.split(chr(10))[0].split(','))} columns")

    call(base, "/simulator/reset", {})
    print("\n  simulator reset -- the station will recover on its own")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

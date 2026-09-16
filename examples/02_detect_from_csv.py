"""Example 2 -- run SkyGuard over a CSV of AWS observations, offline.

No server, no database, no dashboard: point it at a file of readings and get
back an anomaly report plus a corrected-data CSV. This is the shape the problem
statement's "Expected Inputs" describes -- historical AWS datasets or a captured
stream -- and it is the quickest way to try the detector on your own data.

INPUT FORMAT
    station_id,timestamp,temp,humidity,pressure[,wind_speed,wind_dir,rainfall]

    station_id must be one of the eight SkyGuard stations, because the models
    are fitted per station (each has its own climatology and its own calibrated
    residual spread). Wind and rainfall are optional; supply them if you have
    them, since they sharpen the cross-sensor check.

USAGE
    python examples/02_detect_from_csv.py                      # bundled ERA5 sample
    python examples/02_detect_from_csv.py --csv my_station.csv
    python examples/02_detect_from_csv.py --inject spike --station DEL

OUTPUT
    a printed anomaly report, and --out writes the corrected series.
"""
from collections import Counter
from pathlib import Path
import argparse
import csv as csvmod
import os
import sys

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("ARTIFACTS_DIR", str(ROOT / "backend" / "ml_artifacts"))
sys.path.insert(0, str(ROOT / "backend"))

from app import config                          # noqa: E402
from app.engine import DetectionEngine          # noqa: E402

PARAMS = ["temp", "humidity", "pressure", "wind_speed", "wind_dir", "rainfall"]


def load(path, limit):
    """Group readings into ticks -- all stations sharing one timestamp.

    The spatial channel compares a station against its neighbours at the same
    instant, so a reading on its own is not a unit the detector can work with.
    """
    import pandas as pd
    df = pd.read_csv(path, parse_dates=["timestamp"])
    missing = {"station_id", "timestamp", "temp", "humidity", "pressure"} - set(df.columns)
    if missing:
        raise SystemExit(f"{path} is missing required column(s): "
                         f"{', '.join(sorted(missing))}")
    known = set(config.STATIONS)
    unknown = sorted(set(df.station_id.unique()) - known)
    if unknown:
        print(f"  ignoring unknown station(s) {', '.join(unknown)} -- models are "
              f"fitted per station, so only {', '.join(sorted(known))} can be scored")
        df = df[df.station_id.isin(known)]
    if df.empty:
        raise SystemExit("no rows left to score")

    df = df.sort_values("timestamp")
    stamps = df.timestamp.unique()
    if limit:
        stamps = stamps[-limit:]
        df = df[df.timestamp.isin(stamps)]
    for ts, grp in df.groupby("timestamp", sort=True):
        yield [{"station_id": r.station_id, "timestamp": ts.to_pydatetime(),
                **{p: (float(getattr(r, p)) if p in df.columns
                       and getattr(r, p) == getattr(r, p) else None)
                   for p in PARAMS}}
               for r in grp.itertuples()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(ROOT / "backend" / "app" / "data" /
                                         "skyguard_raw.csv"))
    ap.add_argument("--limit", type=int, default=400,
                    help="score only the last N ticks (0 = all)")
    ap.add_argument("--inject", choices=["spike", "drift", "stuck", "corruption"],
                    help="corrupt one station's temperature, to see detection work")
    ap.add_argument("--station", default="DEL")
    ap.add_argument("--out", help="write the corrected series to this CSV")
    args = ap.parse_args()

    path = Path(args.csv)
    if not path.exists():
        raise SystemExit(f"{path} not found")

    engine = DetectionEngine()
    if not engine.ready:
        raise SystemExit("Artifacts missing -- unzip ml/skyguard_artifacts.zip "
                         "into backend/ml_artifacts/")

    print(f"\nscoring {path.name}"
          + (f", injecting a {args.inject} at {args.station}" if args.inject else ""))

    severities, causes = Counter(), Counter()
    findings, corrected_rows = [], []
    scored_n = 0
    held = None
    fault_at = None

    for i, tick in enumerate(load(path, args.limit)):
        # The injector sits between the source and the detector, exactly as it
        # does in the live pipeline: scoring never learns that a value was
        # tampered with, so the detection below is not staged.
        if args.inject:
            n_ticks = args.limit or 400
            if i >= n_ticks * 0.6:
                fault_at = fault_at if fault_at is not None else i
                for r in tick:
                    if r["station_id"] != args.station or r["temp"] is None:
                        continue
                    if args.inject == "spike":
                        r["temp"] += 18.0
                    elif args.inject == "drift":
                        r["temp"] += 0.6 * (i - fault_at + 1)
                    elif args.inject == "stuck":
                        held = r["temp"] if held is None else held
                        r["temp"] = held
                    elif args.inject == "corruption":
                        r["temp"] = 555.0

        for sc in engine.score_tick(tick):
            if sc.get("warming_up"):
                continue
            scored_n += 1
            severities[sc["severity"]] += 1
            causes[sc["likely_cause"]] += 1
            if sc["severity"] != "Normal":
                findings.append(sc)
            c = sc.get("correction")
            if c:
                corrected_rows.append({
                    "timestamp": sc["timestamp"], "station_id": sc["station_id"],
                    "parameter": sc["parameter"],
                    "observed": sc["reading"].get(sc["parameter"]),
                    "corrected": c["value"], "method": c["method"],
                    "likely_cause": sc["likely_cause"]})

    print(f"scored {scored_n} readings past warm-up\n")
    print("severity distribution")
    for k in ("Normal", "Suspicious", "High", "Critical"):
        n = severities.get(k, 0)
        bar = "#" * int(40 * n / max(scored_n, 1))
        print(f"  {k:11} {n:6}  {n/max(scored_n,1):6.2%} {bar}")

    print("\nroot-cause verdicts")
    for cause, n in causes.most_common():
        print(f"  {n:6}  {cause}")

    if findings:
        print(f"\ntop findings (of {len(findings)} non-Normal readings)")
        for sc in sorted(findings, key=lambda s: -s["final_score"])[:5]:
            print(f"  {sc['timestamp']}  {sc['station_id']}  {sc['severity']:9} "
                  f"{sc['parameter']:11} score={sc['final_score']:.2f}")
            print(f"     {sc['likely_cause']}  ({sc['alert_type']})")
            for e in sc["evidence"][:3]:
                print(f"       - {e}")

    if args.inject:
        # Report the injected station on its own. Many readings saturate at
        # score 1.00, so the fault we deliberately created would otherwise be
        # indistinguishable in a list sorted by score -- and "did it catch the
        # thing I broke" is the question this flag exists to answer.
        # Restricted to the parameter actually tampered with. Without that, the
        # "worst" row is whichever of the station's four sensors happened to
        # saturate at 1.00 first -- frequently an unrelated humidity reading,
        # which says nothing about whether the injected temperature fault was
        # caught.
        mine = [s for s in findings
                if s["station_id"] == args.station and s["parameter"] == "temp"]
        print(f"\ninjected {args.inject} at {args.station}: "
              f"{len(mine)} non-Normal readings")
        shapes = Counter(s["alert_type"] for s in mine)
        verdicts = Counter(s["likely_cause"] for s in mine)
        print(f"  shapes   {dict(shapes)}")
        print(f"  verdicts {dict(verdicts)}")
        if mine:
            worst = max(mine, key=lambda s: s["final_score"])
            print(f"  worst    {worst['timestamp']} {worst['parameter']} "
                  f"score={worst['final_score']:.2f} {worst['likely_cause']}")
            for e in worst["evidence"][:4]:
                print(f"    - {e}")
        else:
            print("  NOT DETECTED -- the injection was too small to cross the band, "
                  "or the station lacks history in this window")

    if corrected_rows:
        print(f"\ncorrected values proposed: {len(corrected_rows)}")
        print("  (only where the verdict blames the SENSOR -- a reading")
        print("   attributed to genuine weather is never substituted)")
        for r in corrected_rows[:3]:
            print(f"    {r['station_id']} {r['parameter']}: {r['observed']} "
                  f"-> {r['corrected']} via {r['method']}")
    else:
        print("\nno corrected values proposed -- nothing was blamed on a sensor")

    if args.out:
        out = Path(args.out)
        with out.open("w", newline="", encoding="utf-8") as fh:
            wr = csvmod.DictWriter(fh, fieldnames=["timestamp", "station_id",
                                                   "parameter", "observed",
                                                   "corrected", "method",
                                                   "likely_cause"])
            wr.writeheader()
            wr.writerows(corrected_rows)
        print(f"\nwrote {out} ({len(corrected_rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

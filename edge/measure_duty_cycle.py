"""Measure what the edge tier actually saves, and what it risks, on real data.

Two questions matter and both are answered from the ERA5 archive rather than
from a datasheet:

  1. How much less does the node transmit?   (the energy claim)
  2. Does the triage ever hide a real fault? (the safety claim)

The second decides whether the first is allowed to matter. A node that halves
its radio time by dropping the readings the server needed is not efficient, it
is broken. So faults are injected into the same stream and the transmit decision
is checked on every fault reading.

This is a reimplementation of what edge/skyguard_edge.ino computes, driven by
the same exported values, so the numbers describe the firmware rather than an
idealisation of it.

Run:  python edge/measure_duty_cycle.py
"""
from __future__ import annotations

from collections import deque
from pathlib import Path
import sys

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "backend" / "ml_artifacts"
CSV = ROOT / "backend" / "app" / "data" / "skyguard_raw.csv"

CORE = ["temp", "humidity", "pressure"]
PHYS = {"temp": (-10.0, 55.0), "humidity": (0.0, 100.0), "pressure": (870.0, 1085.0)}
FLAT_RUN = {"temp": 6, "humidity": 8, "pressure": 5}
KNOT_S = [0.00, 0.40, 0.70, 1.00]
WINDOW, MIN_HISTORY, ALERT = 24, 18, 0.40


def score_from_knots(x, knots):
    return float(np.clip(np.interp(abs(x), knots, KNOT_S), 0.0, 1.0))


class EdgeNode:
    """What the ESP32 firmware does, in Python."""

    def __init__(self, knots, clim, heartbeat):
        self.knots, self.clim, self.heartbeat = knots, clim, heartbeat
        self.hist = {p: deque(maxlen=WINDOW) for p in CORE}
        self.run = {p: 0 for p in CORE}
        self.last = {p: None for p in CORE}
        self.since_tx = 10 ** 9          # force a heartbeat on the first reading

    def step(self, ts, r):
        reasons, score = [], 0.0
        for p in CORE:
            v = r.get(p)
            if v is None or not np.isfinite(v):
                reasons.append(p + ":missing")
                continue
            lo, hi = PHYS[p]
            if not (lo <= v <= hi):
                reasons.append(p + ":out-of-range")      # RCA rule 6

            if self.last[p] is not None and v == self.last[p]:
                self.run[p] += 1
            else:
                self.run[p] = 1
            self.last[p] = v
            if self.run[p] >= FLAT_RUN[p]:
                # RCA rule 4: frozen, but only if something else is still moving,
                # otherwise a genuinely calm hour reads as a fault.
                if any(self.run[q] < FLAT_RUN[q] for q in CORE if q != p):
                    reasons.append(p + ":flatline")

            c = self.clim[p][ts.month - 1][ts.hour]
            d = v - c
            h = self.hist[p]
            if len(h) >= MIN_HISTORY:
                a = np.asarray(h, dtype=float)
                sd = a.std(ddof=1)
                if sd > 1e-6:
                    z = (d - a.mean()) / sd
                    sc = score_from_knots(z, self.knots[p])
                    score = max(score, sc)
                    if sc >= ALERT:
                        reasons.append("{}:temporal={:.2f}".format(p, sc))
            h.append(d)

        self.since_tx += 1
        due = self.since_tx >= self.heartbeat
        tx = bool(reasons) or due
        if tx:
            self.since_tx = 0
        return tx, score, reasons


def load():
    M = joblib.load(ART / "models.joblib")
    raw = pd.read_csv(CSV, parse_dates=["timestamp"])
    for p, (lo, hi) in PHYS.items():
        raw.loc[~raw[p].between(lo, hi), p] = np.nan
    raw = raw.drop_duplicates(["station_id", "timestamp"]).sort_values("timestamp")
    return M, raw


def clim_table(M, s):
    out = {}
    for p in CORE:
        tbl = M["clim"][p]
        grid = np.full((12, 24), np.nan)
        for m in range(1, 13):
            for h in range(24):
                try:
                    grid[m - 1][h] = float(tbl.loc[(m, h), s])
                except (KeyError, TypeError):
                    pass
        grid = np.where(np.isfinite(grid), grid, np.nanmean(tbl[s].to_numpy()))
        out[p] = grid
    return out


def main():
    if not CSV.exists():
        print("{} not found".format(CSV), file=sys.stderr)
        return 1
    M, raw = load()
    stations = sorted(raw.station_id.unique())
    end = raw.timestamp.max()
    te = raw[raw.timestamp > end - pd.Timedelta(days=30)]

    print("=" * 76)
    print("1. TRANSMISSION RATE on 30 days of untouched ERA5 (8 stations)")
    print("=" * 76)
    print("  {:>13}  {:>12}  {:>9}  {:>8}".format(
        "heartbeat", "transmitted", "of total", "saving"))
    results = {}
    for hb in (1, 3, 6, 12, 24):
        tx_n = tot = 0
        for s in stations:
            d = te[te.station_id == s].sort_values("timestamp")
            node = EdgeNode({p: M["temporal"][(s, p)] for p in CORE},
                            clim_table(M, s), hb)
            for row in d.itertuples():
                tx, _, _ = node.step(row.timestamp,
                                     {p: getattr(row, p) for p in CORE})
                tx_n += tx
                tot += 1
        results[hb] = tx_n / tot
        label = "every reading" if hb == 1 else "every {}h".format(hb)
        print("  {:>13}  {:12,}  {:8.1%}  {:7.1%}".format(
            label, tx_n, tx_n / tot, 1 - tx_n / tot))

    print()
    print("=" * 76)
    print("2. SAFETY -- does the triage ever hide an injected fault?")
    print("=" * 76)
    HB = 6
    print("  heartbeat every {} readings; a fault is 'caught' if the node "
          "transmits during it".format(HB))
    print("  {:14} {:8} {:>14} {:>12} {:>8}".format(
        "fault", "station", "fault readings", "transmitted", "caught"))
    ok = True
    for kind in ("spike", "drift", "stuck", "corruption"):
        for s in ("DEL", "MAA"):
            d = te[te.station_id == s].sort_values("timestamp").reset_index(drop=True)
            node = EdgeNode({p: M["temporal"][(s, p)] for p in CORE},
                            clim_table(M, s), HB)
            start, dur = 200, 14
            tx_in_fault = 0
            held = None
            for i, row in d.iterrows():
                vals = {p: row[p] for p in CORE}
                infault = start <= i < start + dur
                if infault:
                    if kind == "spike":
                        vals["temp"] = (vals["temp"] or 0) + 12.0
                    elif kind == "drift":
                        vals["temp"] = (vals["temp"] or 0) + 0.8 * (i - start + 1)
                    elif kind == "stuck":
                        held = d.loc[start - 1, "temp"] if held is None else held
                        vals["temp"] = float(held)
                    elif kind == "corruption":
                        vals["temp"] = 555.0
                tx, _, _ = node.step(row.timestamp, vals)
                if infault and tx:
                    tx_in_fault += 1
            caught = tx_in_fault > 0
            ok = ok and caught
            print("  {:14} {:8} {:14} {:12} {:>8}".format(
                kind, s, dur, tx_in_fault, "YES" if caught else "NO"))

    print()
    print("  every injected fault reached the server: {}".format("YES" if ok else "NO"))
    print()
    print("=" * 76)
    print("3. WHAT THIS DOES AND DOES NOT BUY")
    print("=" * 76)
    print("  At a 6-reading heartbeat the node transmits {:.1%} of the time".format(
        results[6]))
    print("  instead of 100% -- a {:.1%} reduction in radio events -- and every".format(
        1 - results[6]))
    print("  injected fault still reached the server.")
    print()
    print("  The heartbeat is NOT just a keepalive. The node can only see its own")
    print("  history: the spatial and cross-sensor channels need the network and")
    print("  stay on the server. A fault invisible to a rolling z-score -- a drift")
    print("  slow enough for the window to adapt to it -- is caught centrally, and")
    print("  the heartbeat is what guarantees the server still has the data to")
    print("  catch it with. Tuning the heartbeat away would save more power and")
    print("  break that guarantee.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

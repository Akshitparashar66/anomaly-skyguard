"""Cross-sensor models restricted to the three parameters the problem statement
names: temperature, atmospheric pressure, relative humidity.

SIH26073 says the system must detect anomalies "using only" those three. The
default SkyGuard bundle predicts each sensor from every other sensor, wind and
rainfall included, because more predictors make a sharper consistency check --
and a real AWS reports them anyway. But "only" is a compliance claim a judge can
test, so the three-parameter configuration has to exist and has to be measured,
not asserted.

Only the CROSS-SENSOR models need refitting. The temporal channel is a rolling
z-score of one parameter against its own history, and the spatial channel
compares one parameter across stations; neither has ever touched wind. So this
script emits a drop-in overlay -- `cross` and `cross_cols` for the three core
parameters -- and the engine merges it over the base bundle when CORE_ONLY=1.

Run:  python ml/train_core3.py
Out:  backend/ml_artifacts/models_core3.joblib
"""
from pathlib import Path
import sys
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "backend" / "app" / "data" / "skyguard_raw.csv"
OUT = ROOT / "backend" / "ml_artifacts" / "models_core3.joblib"

STATIONS = ["DEL", "JAI", "CHD", "BOM", "PNQ", "BHO", "CCU", "MAA"]
PARAMS = ["temp", "humidity", "pressure", "rainfall"]
CORE = ["temp", "humidity", "pressure"]          # the three the spec names
PHYS = {"temp": (-10, 55), "humidity": (0, 100), "pressure": (870, 1085),
        "rainfall": (0, 200)}
KNOT_Q = [50.0, 95.0, 99.0, 99.5]

if not RAW.exists():
    sys.exit(f"{RAW} not found -- fetch it with ml/train_skyguard.ipynb section 2 first.")


def knots_from(resid):
    v = np.abs(np.asarray(resid, dtype=float))
    v = v[np.isfinite(v)]
    if v.size < 100:
        return [0.0, 1.0, 2.0, 3.0]
    k = list(np.percentile(v, KNOT_Q))
    for i in range(1, len(k)):                   # np.interp needs strictly increasing x
        k[i] = max(k[i], k[i - 1] + 1e-6)
    return [float(x) for x in k]


t0 = time.time()
# The archive still has wind columns from the original download; they are not
# loaded. Cleaning is per column, so dropping them changes no fitted value.
raw = pd.read_csv(RAW, parse_dates=["timestamp"],
                  usecols=["timestamp", "station_id", *PARAMS])
raw = raw[raw.station_id.isin(STATIONS)]
# Identical cleaning to the main notebook. A different cleaning rule here would
# make the two bundles incomparable, which would defeat the point of measuring
# the cost of the restriction.
for p, (lo, hi) in PHYS.items():
    raw.loc[~raw[p].between(lo, hi), p] = np.nan
raw = raw.drop_duplicates(["station_id", "timestamp"]).sort_values("timestamp")
piv = {p: raw.pivot(index="timestamp", columns="station_id", values=p)
              .interpolate(limit=3) for p in PARAMS}
ts = piv["temp"].index

tf = pd.DataFrame(index=ts)
tf["h_sin"] = np.sin(2 * np.pi * ts.hour / 24)
tf["h_cos"] = np.cos(2 * np.pi * ts.hour / 24)
tf["d_sin"] = np.sin(2 * np.pi * ts.dayofyear / 365)
tf["d_cos"] = np.cos(2 * np.pi * ts.dayofyear / 365)

# Same chronological three-way split as the main notebook: fit on the oldest
# rows, measure residual quantiles on rows the model never saw, hold out the
# final 30 days entirely.
t_end = ts.max()
te_from = t_end - pd.Timedelta(days=30)
cal_from = te_from - pd.Timedelta(days=150)
FIT = ts[ts <= cal_from]
CAL = ts[(ts > cal_from) & (ts <= te_from)]
print(f"fit {len(FIT)}h | calib {len(CAL)}h | test {len(ts[ts > te_from])}h")

cross, cross_cols = {}, {}
for s in STATIONS:
    feats = pd.concat([pd.DataFrame({p: piv[p][s] for p in CORE}), tf], axis=1)
    for y in CORE:
        X, Y = feats.drop(columns=[y]), feats[y]
        cross_cols[y] = list(X.columns)          # inference must match this order
        ok = X.notna().all(1) & Y.notna()
        m = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.08,
                                          random_state=0)
        m.fit(X[ok & ts.isin(FIT)], Y[ok & ts.isin(FIT)])
        c = ok & ts.isin(CAL)
        cross[(s, y)] = (m, knots_from(Y[c] - m.predict(X[c])))
    print(f"  {s} core3 cross knots(temp): "
          f"{[round(v, 2) for v in cross[(s, 'temp')][1]]}")

OUT.parent.mkdir(parents=True, exist_ok=True)
joblib.dump({"cross": cross, "cross_cols": cross_cols, "modeled": CORE,
             "core_params": CORE}, OUT)
print(f"\nwrote {OUT} ({OUT.stat().st_size/1e6:.1f} MB) in {time.time()-t0:.0f}s")
print(f"predictors per target: {cross_cols['temp']}")

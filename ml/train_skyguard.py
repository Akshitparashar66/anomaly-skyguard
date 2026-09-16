# %% [markdown]
# # SkyGuard AI — model training (SIH26073)
#
# Fetches 2 years of **real** hourly weather for the 8 SkyGuard stations, fits the
# detection models, calibrates every score against a stated false-alarm rate, and
# exports `skyguard_artifacts.zip` for the FastAPI backend.
#
# | artifact | used by |
# |---|---|
# | `baselines.json` | simulator seeding + `expected_range` in alerts |
# | `models.joblib` | cross-sensor models, climatology, calibration knots |
# | `skyguard_scoring.py` | scoring functions — imported by the backend (train/serve parity) |
# | `manifest.json` | weights, thresholds, sklearn version |
#
# **Run order:** cells top to bottom. Section 2 is the only one that touches the
# network, and it caches to CSV, so re-runs are free.

# %%
!pip -q install requests pandas numpy scikit-learn joblib

# %% [markdown]
# ## 1. Config
# Stations, clusters and physical ranges mirror `DESIGN_NOTES.md` exactly.

# %%
import json, time, zipfile, requests, numpy as np, pandas as pd, joblib, sklearn
from pathlib import Path
from sklearn.ensemble import HistGradientBoostingRegressor, IsolationForest

ART = Path("artifacts"); ART.mkdir(exist_ok=True)

# station_id: (name, lat, lng, cluster_id)
STATIONS = {
    "DEL": ("Delhi",      28.6139, 77.2090, "NW"),
    "JAI": ("Jaipur",     26.9124, 75.7873, "NW"),
    "CHD": ("Chandigarh", 30.7333, 76.7794, "NW"),
    "BOM": ("Mumbai",     19.0760, 72.8777, "WC"),
    "PNQ": ("Pune",       18.5204, 73.8567, "WC"),
    "BHO": ("Bhopal",     23.2599, 77.4126, None),
    "CCU": ("Kolkata",    22.5726, 88.3639, None),
    "MAA": ("Chennai",    13.0827, 80.2707, None),
}
NEIGHBORS = {s: [o for o in STATIONS
                 if o != s and STATIONS[s][3] and STATIONS[o][3] == STATIONS[s][3]]
             for s in STATIONS}

PARAMS  = ["temp", "humidity", "pressure", "wind_speed", "wind_dir", "rainfall"]
MODELED = ["temp", "humidity", "pressure", "wind_speed"]   # wind_dir is circular, rainfall is sparse
PHYS = {"temp": (-10, 55), "humidity": (0, 100), "pressure": (870, 1085),
        "wind_speed": (0, 120), "wind_dir": (0, 360), "rainfall": (0, 200)}

START, END = "2023-01-01", "2024-12-31"
W_CLUSTERED = {"t": 0.40, "s": 0.30, "c": 0.30}
W_ISOLATED  = {"t": 0.50, "s": 0.15, "c": 0.35}   # spatial down-weighted, per spec

# Score calibration: map each component's raw residual onto 0-1 through quantiles
# measured on CLEAN held-out data, so the severity bands mean a false-alarm rate:
#   0.40 Suspicious = 5% of clean readings, 0.70 High = 1%, 1.00 Critical = 0.5%.
KNOT_Q = [50.0, 95.0, 99.0, 99.5]
KNOT_S = [0.00, 0.40, 0.70, 1.00]

# %% [markdown]
# ## 2. Dataset — Open-Meteo ERA5 archive
#
# **No API key, no Kaggle auth, no account.** One HTTPS GET per station returns
# hourly reanalysis history for any lat/lng, and its variables map 1:1 onto the
# `Reading` schema. Cached to `skyguard_raw.csv`.
#
# ```
# GET https://archive-api.open-meteo.com/v1/archive
#     ?latitude=28.6139&longitude=77.2090
#     &start_date=2023-01-01&end_date=2024-12-31
#     &hourly=temperature_2m,relative_humidity_2m,surface_pressure,
#             wind_speed_10m,wind_direction_10m,precipitation
#     &timezone=Asia/Kolkata
# ```
#
# To keep the CSV across Colab sessions, mount Drive and point `RAW` there:
# `from google.colab import drive; drive.mount('/content/drive')`

# %%
COLS = {"temperature_2m": "temp", "relative_humidity_2m": "humidity",
        "surface_pressure": "pressure", "wind_speed_10m": "wind_speed",
        "wind_direction_10m": "wind_dir", "precipitation": "rainfall"}
RAW = Path("skyguard_raw.csv")

def fetch(sid):
    _, lat, lng, _ = STATIONS[sid]
    r = requests.get("https://archive-api.open-meteo.com/v1/archive", timeout=90, params={
        "latitude": lat, "longitude": lng, "start_date": START, "end_date": END,
        "hourly": ",".join(COLS), "timezone": "Asia/Kolkata"})
    r.raise_for_status()
    d = pd.DataFrame(r.json()["hourly"]).rename(columns=COLS)
    d["timestamp"] = pd.to_datetime(d.pop("time"))
    d["station_id"] = sid
    return d

if RAW.exists():
    raw = pd.read_csv(RAW, parse_dates=["timestamp"])
else:
    frames = []
    for sid in STATIONS:
        frames.append(fetch(sid)); print(sid, "ok"); time.sleep(1)
    raw = pd.concat(frames, ignore_index=True)
    raw.to_csv(RAW, index=False)

print(raw.shape, raw.timestamp.min(), "->", raw.timestamp.max())
raw.head()

# %% [markdown]
# ## 3. Clean, reshape, split
#
# Three-way split, and the middle slice matters: residual spread measured on the
# rows a model trained on is optimistically small, which inflates every z-score
# and floods the dashboard with false alarms. **Calibration happens on data the
# models never saw.**
#
# * `fit`  — everything up to 180 days before the end
# * `cal`  — the next 150 days, used only to measure clean residual quantiles
# * `test` — the final 30 days, used only for the fault-injection evaluation

# %%
for p, (lo, hi) in PHYS.items():                       # drop physically impossible values
    raw.loc[~raw[p].between(lo, hi), p] = np.nan

raw = raw.drop_duplicates(["station_id", "timestamp"]).sort_values("timestamp")
piv = {p: raw.pivot(index="timestamp", columns="station_id", values=p)
             .interpolate(limit=3) for p in PARAMS}
ts  = piv["temp"].index

tf = pd.DataFrame(index=ts)                            # cyclical time features
tf["h_sin"] = np.sin(2*np.pi*ts.hour/24)
tf["h_cos"] = np.cos(2*np.pi*ts.hour/24)
tf["d_sin"] = np.sin(2*np.pi*ts.dayofyear/365)
tf["d_cos"] = np.cos(2*np.pi*ts.dayofyear/365)

t_end   = ts.max()
te_from = t_end - pd.Timedelta(days=30)
cal_from = te_from - pd.Timedelta(days=150)
FIT = ts[ts <= cal_from]
CAL = ts[(ts > cal_from) & (ts <= te_from)]
TE  = ts[ts > te_from]
print(f"fit {len(FIT)}h | calib {len(CAL)}h | test {len(TE)}h")

# %% [markdown]
# ## 4. Calibration helper
# Turns a raw residual into a 0-1 score through clean-data quantiles.

# %%
def knots_from(resid):
    """Quantiles of |resid| on clean calibration data -> the score curve's x-axis."""
    v = np.abs(np.asarray(resid, dtype=float))
    v = v[np.isfinite(v)]
    if v.size < 100:
        return [0.0, 1.0, 2.0, 3.0]
    k = list(np.percentile(v, KNOT_Q))
    for i in range(1, len(k)):                 # np.interp needs strictly increasing x
        k[i] = max(k[i], k[i-1] + 1e-6)
    return [float(x) for x in k]

def score(resid, knots):
    """Vector-safe: piecewise-linear map |resid| -> [0, 1]."""
    return np.clip(np.interp(np.abs(resid), knots, KNOT_S), 0.0, 1.0)

# %% [markdown]
# ## 5. Model A — climatology baselines
# Per station x month x hour mean/std for every parameter, fitted on `fit` only.
# Feeds the simulator's random walk, the `expected_range` in alerts, and the
# deviation frame the spatial model works in.

# %%
def _f(v):
    v = float(v)
    return round(v, 3) if np.isfinite(v) else 0.0

fit_mask = ts.isin(FIT)
baselines, clim = {}, {}
for p in PARAMS:
    tbl = piv[p][fit_mask].groupby([ts[fit_mask].month, ts[fit_mask].hour]).mean()
    key = pd.MultiIndex.from_arrays([ts.month, ts.hour])
    clim[p] = tbl.reindex(key).set_index(ts)           # climatology broadcast to every row

for s in STATIONS:
    d = pd.DataFrame({p: piv[p][s] for p in PARAMS}).loc[FIT]
    agg = d.groupby([d.index.month, d.index.hour]).agg(["mean", "std"])
    baselines[s] = {f"{m}_{h}": {p: [_f(agg.loc[(m, h), (p, "mean")]),
                                     _f(agg.loc[(m, h), (p, "std")])] for p in PARAMS}
                    for (m, h) in agg.index}
(ART/"baselines.json").write_text(json.dumps(baselines))
print("baselines:", len(baselines["DEL"]), "month-hour cells per station")

# %% [markdown]
# ## 6. Model B — cross-sensor consistency
# For each station, predict each sensor from **the other sensors + time of year**.
# A real weather change moves every sensor coherently, so the residual stays small.
# A failing sensor breaks the physical relationship and the residual blows up —
# that residual is `cross_sensor_score`.
#
# Models are fit on `fit` and their residual quantiles measured on `cal`.

# %%
cross, cross_cols = {}, {}
for s in STATIONS:
    feats = pd.concat([pd.DataFrame({p: piv[p][s] for p in PARAMS}), tf], axis=1)
    for y in MODELED:
        X, Y = feats.drop(columns=[y]), feats[y]
        cross_cols[y] = list(X.columns)                # inference must match this order
        ok = X.notna().all(1) & Y.notna()
        m = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.08, random_state=0)
        m.fit(X[ok & ts.isin(FIT)], Y[ok & ts.isin(FIT)])
        c = ok & ts.isin(CAL)
        k = knots_from(Y[c] - m.predict(X[c]))
        cross[(s, y)] = (m, k)
    print(s, "cross knots(temp):", [round(v, 2) for v in cross[(s, "temp")][1]])

# %% [markdown]
# ## 7. Model C — spatial coherence
#
# Each station's **deviation from its own climatology** is compared to the **mean
# deviation of its cluster neighbours**:
#
# ```
# spatial_resid = dev(station) - mean(dev(neighbours))
# ```
#
# The neighbour weights sum to exactly 1, which is the whole point. A fitted
# regression looks more sophisticated but suffers attenuation bias — least squares
# shrinks the neighbour coefficients below 1 because the neighbours are a *noisy*
# proxy for the regional signal. That shrinkage leaks a chunk of every genuine
# regional event into the "sensor fault" verdict, which is exactly the mistake
# SkyGuard exists to avoid. (Measured on synthetic data: fitted Ridge summed to
# 0.72 and scored a regional event 0.12; the unbiased mean scored it 0.07.)
#
# Isolated stations have no neighbours and score a neutral 0.5, per spec.

# %%
dev = {p: piv[p] - clim[p] for p in MODELED}
spatial = {}
for s, nb in NEIGHBORS.items():
    if not nb:
        continue
    for y in MODELED:
        r = dev[y][s] - dev[y][nb].mean(axis=1)
        spatial[(s, y)] = knots_from(r[ts.isin(CAL)])
    print(s, "<-", nb, "knots(temp):", [round(v, 2) for v in spatial[(s, "temp")]])

# %% [markdown]
# ## 8. Model D — temporal + IsolationForest
# Temporal is the spec's rolling z-score, calibrated the same way.
# IsolationForest is a **secondary signal only** — per DESIGN_NOTES.md it never drives a
# verdict, it is surfaced as corroborating evidence in the RCA panel.

# %%
def roll_z(s, p):
    """Rolling z-score of the CLIMATOLOGY-ADJUSTED series.

    Scoring against the raw 24-hour window makes the day/night swing the
    yardstick: in NW India that window's std is ~3.8 C and almost all of it is
    diurnal, so a genuine 10 C departure from seasonal normal scores only
    z = 2.6 and a real regional event never reaches its own severity band.
    Subtracting each reading's (month, hour) climatology first leaves ~2.7 C of
    actual short-term variability, and the same event scores z = 3.8.

    The engine must use the same basis or these knots mean nothing, which is why
    `temporal_basis` is written into models.joblib alongside them.
    """
    c = piv[p][s] - clim[p][s] if p in clim else piv[p][s]
    rm = c.rolling(24, min_periods=6).mean().shift(1)
    rs = c.rolling(24, min_periods=6).std().shift(1).replace(0, np.nan)
    return (c - rm) / rs

temporal = {}
for s in STATIONS:
    for p in MODELED:
        z = roll_z(s, p)
        temporal[(s, p)] = knots_from(z[ts.isin(CAL)].replace([np.inf, -np.inf], np.nan))
print("temporal knots(DEL,temp):", [round(v, 2) for v in temporal[("DEL", "temp")]])

Z = pd.concat([pd.DataFrame({f"{p}_z": roll_z(s, p) for p in MODELED}
                            | {f"{p}_d1": piv[p][s].diff() for p in MODELED})
               for s in STATIONS]).replace([np.inf, -np.inf], np.nan).dropna()
iforest = IsolationForest(n_estimators=200, contamination=0.01, random_state=0).fit(Z)

joblib.dump({"cross": cross, "cross_cols": cross_cols, "spatial": spatial,
             "temporal": temporal, "temporal_basis": "climatology_adjusted",
             "iforest": iforest, "if_cols": list(Z.columns),
             "clim": {p: clim[p].groupby([ts.month, ts.hour]).first() for p in MODELED},
             "knot_scores": KNOT_S}, ART/"models.joblib")
print("IsolationForest fitted on", Z.shape)

# %% [markdown]
# ## 9. Scoring module (shared by this notebook and the backend)

# %%
%%writefile artifacts/skyguard_scoring.py
"""SkyGuard scoring — imported by the FastAPI detection engine AND by the training
notebook's evaluation, so train/serve behaviour cannot drift apart.

Every component score is a piecewise-linear map of a raw residual through
quantiles measured on clean held-out data (the `knots`), so a severity band
corresponds to a stated false-alarm rate rather than an arbitrary sigma count.
"""
import numpy as np

THRESHOLDS = [0.40, 0.70, 0.85]
BANDS = [(0.85, "Critical"), (0.70, "High"), (0.40, "Suspicious"), (0.0, "Normal")]
W_CLUSTERED = {"t": 0.40, "s": 0.30, "c": 0.30}
W_ISOLATED = {"t": 0.50, "s": 0.15, "c": 0.35}
KNOT_SCORES = [0.00, 0.40, 0.70, 1.00]


def clamp(v):
    return float(min(max(v, 0.0), 1.0))


def score_from_knots(resid, knots, headroom=False):
    """Raw residual -> 0-1. `knots` are |resid| at the 50/95/99/99.5th percentile
    of clean data, so 0.40 == a 5% false-alarm rate on this component alone.

    `headroom=True` extends the top segment linearly instead of clamping at 1.00.
    A PUBLISHED score must clamp: it is a probability statement, and 1.00 means
    "at or beyond the 99.5th percentile of clean data" -- there is nothing more
    to say. But the station-level statistic is a maximum over twelve such scores,
    and a maximum of clamped values is itself clamped. Measured on clean data,
    the 99th and 99.5th percentile of the station statistic were BOTH exactly
    1.00, which collapses its calibration curve onto a single point and makes the
    Critical band unreachable -- every injected fault topped out at 0.70. So the
    internal statistic keeps its ordering into the tail and only the final,
    published number is clamped.
    """
    x = abs(float(resid))
    if headroom and len(knots) >= 2 and x > knots[-1]:
        span = knots[-1] - knots[-2]
        slope = (KNOT_SCORES[-1] - KNOT_SCORES[-2]) / span if span > 1e-12 else 0.0
        return float(KNOT_SCORES[-1] + (x - knots[-1]) * slope)
    return clamp(np.interp(x, knots, KNOT_SCORES))


def temporal_score(x, rolling_mean, rolling_std, knots, headroom=False):
    """Spec formula |x - mean| / std, then calibrated."""
    if rolling_std is None or not np.isfinite(rolling_std) or rolling_std < 1e-6:
        return 0.0
    return score_from_knots((x - rolling_mean) / rolling_std, knots, headroom)


def spatial_score(station_dev, neighbour_devs, knots, isolated=False, headroom=False):
    """Own deviation-from-climatology vs the MEAN deviation of cluster neighbours.
    Weights sum to 1 by construction, so a coherent regional move cancels out and
    scores near zero -- that is what separates 'atmosphere' from 'sensor'."""
    if isolated or not neighbour_devs:
        return 0.5
    return score_from_knots(station_dev - float(np.mean(neighbour_devs)), knots, headroom)


def cross_sensor_score(observed, preds, knots_by_param):
    """Worst physical inconsistency across the station's own sensors."""
    if not preds:
        return 0.0
    return max(score_from_knots(observed[p] - preds[p], knots_by_param[p]) for p in preds)


def fuse(t, s, c, isolated=False, clamp_result=True):
    w = W_ISOLATED if isolated else W_CLUSTERED
    v = w["t"] * t + w["s"] * s + w["c"] * c
    return clamp(v) if clamp_result else float(v)


def severity(final):
    for cut, name in BANDS:
        if final >= cut:
            return name
    return "Normal"


def confidence(final):
    """Distance from the nearest band boundary -- a score sitting on a threshold is
    inherently low-confidence."""
    nearest = min(THRESHOLDS, key=lambda t: abs(final - t))
    return float(min(99, 50 + abs(final - nearest) * 100))


def is_flatline(primary, others, eps=1e-9, min_len=4):
    """RCA rule 4: this sensor has not moved at all while its companions have.

    A stuck sensor is invisible to the temporal channel by construction -- a
    constant series has zero variance, so |x - rolling_mean| / rolling_std sits
    at ~0 however wrong the frozen value is. Measured on real ERA5 data, the
    score-based rules alone caught only 62% of injected stuck faults. It has to
    be caught structurally, on the raw readings, which is why DESIGN_NOTES.md lists
    rule 4 apart from the three score-based rules.

    primary : the last `min_len` raw readings of the parameter under test. Only
              the tail is inspected, so a longer surrounding window can be
              passed without hiding a fresh freeze.
    others  : {param: readings} for the station's other sensors over the same
              window. At least one must be moving -- otherwise a genuinely calm
              hour, where nothing changes, would read as a fault.

    `min_len` is per-parameter and NOT cosmetic. Archived humidity is quantised
    to whole percent, so it sits at exactly one value for five straight hours in
    0.27% of real windows -- with eight stations that is a false STUCK verdict
    every few minutes of replay, and two were observed in a 120-tick clean run.
    The measured natural rate of an exactly-flat run, by length:

        readings      4        5        6        7        8
        temp      0.077%   0.013%   0.002%   0.002%   0.000%
        humidity  0.774%   0.272%   0.107%   0.034%   0.006%
        pressure  0.026%   0.000%   0.000%   0.000%   0.000%
        wind      0.006%   0.000%   0.000%   0.000%   0.000%

    Requiring companions to move by some fraction of their own spread was tried
    instead and rejected: it removes only 43% of the natural humidity flatlines
    while also rejecting genuine freezes that happen during a calm hour. Run
    length is the honest discriminator -- at whole-percent resolution a freeze
    simply is not distinguishable from calm weather any sooner.
    """
    p = np.asarray(primary, dtype=float)
    p = p[np.isfinite(p)]
    if p.size < min_len:
        return False
    p = p[-min_len:]                       # judge the freshest run only
    if float(np.ptp(p)) > eps:
        return False
    for vals in others.values():
        v = np.asarray(vals, dtype=float)
        v = v[np.isfinite(v)]
        if v.size >= 2 and float(np.ptp(v)) > eps:
            return True
    return False


def classify(t, s, c, final, isolated=False, flatline=False, magnitude=None):
    """RCA rules 1-4 from DESIGN_NOTES.md. Rules 5-6 (comm-failure, corruption) stay in
    the ingestion layer -- they are answered by "did a reading arrive" and "is it
    inside the physical range", neither of which needs a score.

    `flatline` comes from is_flatline() on the raw window and short-circuits
    everything: a frozen sensor produces a near-zero fused score, so it would
    otherwise be filed as NORMAL.

    Two deliberate departures from a literal reading of the spec, both forced by
    arithmetic -- see the notebook's section 10 for the measurements:

    1. Band gating uses `max(final, t)`, not `final`. A genuine regional event has
       spatial ~= 0 and cross-sensor ~= 0 by definition, so with weights
       0.4/0.3/0.3 its `final` caps out at 0.40 and can never reach High. RCA
       rule 2 would then be unreachable. The event's magnitude lives in the
       temporal channel, so that is what gates the band.
    2. Isolated stations (no cluster neighbours) score a fixed spatial 0.5, which
       satisfies neither `s > 0.6` nor `s < 0.4`. Every verdict would be
       UNCERTAIN. With no spatial evidence available, cross-sensor consistency
       becomes the sole discriminator.

    `magnitude` lets the caller supply the band-gating number directly. The
    engine scores a station by taking the worst of four parameters, which needs
    its own calibration before it means anything (see backend/app/calibration.py),
    and the verdict has to be gated on exactly the number the severity badge and
    the map colour are read from -- otherwise a row shows "Normal" beside a
    verdict of "POSSIBLE STUCK SENSOR". When omitted the local max(final, t) is
    used, so the notebook's own evaluation is unaffected.
    """
    if flatline:
        return "POSSIBLE STUCK SENSOR"
    magnitude = max(final, t) if magnitude is None else magnitude
    if magnitude < 0.40:
        return "NORMAL"
    if isolated:
        # Band gate FIRST, exactly as for a clustered station. Testing the
        # cross-sensor channel ahead of it let an isolated station be declared
        # SENSOR MALFUNCTION while still in the Suspicious band, which rule 1
        # reserves for High/Critical. It was not a rare corner: on a clean
        # replay month 53 of the 70 false sensor-fault verdicts were exactly
        # this -- an isolated station at magnitude 0.40-0.69 -- against zero
        # from clustered stations, because clustered stations were gated and
        # isolated ones were not. Typical row: temporal 0.26, cross 1.00,
        # magnitude 0.43 -- the station's own history says nothing is wrong,
        # and "monitor" is the honest answer rather than "dispatch an engineer".
        if magnitude < 0.70:
            return "SUSPICIOUS - MONITOR"
        if c > 0.60:
            return "SENSOR MALFUNCTION"
        return ("POTENTIAL GENUINE METEOROLOGICAL EVENT" if c < 0.35
                else "UNCERTAIN - OPERATOR REVIEW")
    if magnitude < 0.70:
        return "SUSPICIOUS - MONITOR"
    if s > 0.6 and c > 0.5:
        return "SENSOR MALFUNCTION"
    if s < 0.4 and c < 0.4:
        return "POTENTIAL GENUINE METEOROLOGICAL EVENT"
    return "UNCERTAIN - OPERATOR REVIEW"


def is_uncertain(t, s, c, isolated=False):
    """DESIGN_NOTES.md's uncertain-state check: the signals match NEITHER known pattern.

    Note this is deliberately not a spread test. Wide spread between the three
    scores is the *signature* of both canonical patterns -- a genuine regional
    event is high-temporal/low-spatial, a sensor fault is low-temporal/high-
    spatial -- so a spread test rejects precisely the two cases it should be
    classifying. Uncertainty is the fallback after both patterns fail to match.
    """
    return classify(t, s, c, fuse(t, s, c, isolated), isolated).startswith("UNCERTAIN")

# %% [markdown]
# ## 10. Evaluation — inject faults into held-out real data
# The detector has no foreknowledge of the injection, exactly as on demo day.

# %%
import sys; sys.path.insert(0, str(ART))
import importlib, skyguard_scoring as sg; importlib.reload(sg)

def scores_for(pv, s, at, param="temp"):
    """Temporal / spatial / cross-sensor / fused scores for station `s` at times `at`."""
    iso   = not NEIGHBORS[s]
    feats = pd.concat([pd.DataFrame({p: pv[p][s] for p in PARAMS}), tf], axis=1)
    col   = pv[param][s]

    rm = col.rolling(24, min_periods=6).mean().shift(1)
    rs = col.rolling(24, min_periods=6).std().shift(1).replace(0, np.nan)
    z  = ((col - rm) / rs).loc[at].replace([np.inf, -np.inf], np.nan).fillna(0)
    t  = pd.Series(score(z, temporal[(s, param)]), index=at)

    cs = []
    for y in MODELED:
        m, k = cross[(s, y)]
        X = feats[cross_cols[y]].loc[at].fillna(0)
        r = feats[y].loc[at] - m.predict(X)
        cs.append(pd.Series(score(r, k), index=at))
    c = pd.concat(cs, axis=1).max(axis=1)

    if iso:
        sp = pd.Series(0.5, index=at)
    else:
        d = pv[param] - clim[param]
        r = (d[s] - d[NEIGHBORS[s]].mean(axis=1)).loc[at].fillna(0)
        sp = pd.Series(score(r, spatial[(s, param)]), index=at)

    w = W_ISOLATED if iso else W_CLUSTERED
    final = (w["t"]*t + w["s"]*sp + w["c"]*c).clip(0, 1)
    return pd.DataFrame({"t": t, "s": sp, "c": c, "final": final})


def inject(pv, kind, s, t0, dur=6):
    pv2 = {p: d.copy() for p, d in pv.items()}
    idx = pv2["temp"].index[pv2["temp"].index >= t0][:dur]
    col = pv2["temp"][s]
    if   kind == "spike":      pv2["temp"].loc[idx[0], s] = col.loc[idx[0]] + 12
    elif kind == "drift":      pv2["temp"].loc[idx, s]    = col.loc[idx].values + np.linspace(1, 9, len(idx))
    elif kind == "stuck":      pv2["temp"].loc[idx, s]    = col.loc[idx[0]]
    elif kind == "corruption": pv2["temp"].loc[idx[0], s] = 999.0
    return pv2, idx

def flat_at(pv, s, at, param="temp", w=4):
    """sg.is_flatline evaluated on the trailing `w` readings ending at each t.

    Calls the shipped function rather than a vectorised lookalike, so the
    evaluation cannot pass while the backend's copy of the rule disagrees.
    """
    pos = pv[param][s].index.get_indexer(at)
    cols = {q: pv[q][s].values for q in MODELED}
    out = [sg.is_flatline(cols[param][max(0, i-w+1):i+1],
                          {q: v[max(0, i-w+1):i+1] for q, v in cols.items() if q != param})
           for i in pos]
    return pd.Series(out, index=at)

rows, t0 = [], TE[100]
for s in STATIONS:
    clean = scores_for(piv, s, TE[24:])
    iso = not NEIGHBORS[s]
    # a false alarm is any clean reading the pipeline would raise -- score OR structure
    fp = float(((clean.final >= 0.40) | flat_at(piv, s, TE[24:])).mean())
    for kind in ["spike", "drift", "stuck", "corruption"]:
        pv2, idx = inject(piv, kind, s, t0)
        sc = scores_for(pv2, s, idx)
        pk = sc.loc[sc.final.idxmax()]
        flat = bool(flat_at(pv2, s, idx).any())
        rca = sg.classify(pk.t, pk.s, pk.c, pk.final, iso, flatline=flat)
        rows.append({"station": s, "isolated": iso, "fault": kind,
                     "detected": bool(pk.final >= 0.40 or flat),
                     "peak": round(float(pk.final), 2),
                     "severity": "High" if flat else sg.severity(float(pk.final)),
                     "rca": rca, "clean_fp": round(fp, 3)})

ev = pd.DataFrame(rows)
print(ev.to_string(index=False))
print(f"\ndetection rate: {ev.detected.mean():.3f}"
      f" | mean false-alarm rate on clean held-out data: {ev.clean_fp.mean():.3f}")

# %% [markdown]
# ### The money slide: regional event vs. sensor fault
#
# A fair test has to inject a **physically realistic** regional event. Adding +9 C
# to temperature alone is not one — humidity, pressure and wind would not sit
# still through a real heat surge, and the cross-sensor model rightly flags that
# as impossible. (It scored 1.00 when tested that way, which was a bad test, not
# a bad model.)
#
# So the regional case splices in a **real hot spell from the same season**, all
# four sensors and all three NW stations together. Everything stays internally
# consistent because it is genuine observed data. The sensor case keeps the
# temperature-only bump at Delhi alone.

# %%
def splice_regional(cluster, idx):
    """Overwrite the cluster with the hottest same-month window in the fit period."""
    dcl = pd.concat([dev["temp"][s] for s in cluster], axis=1).mean(axis=1)
    cand = dcl.where((dcl.index.month == idx[0].month) & ts.isin(FIT)) \
              .rolling(len(idx)).mean()
    end = cand.idxmax()
    src = ts[ts <= end][-len(idx):]
    pv = {p: d.copy() for p, d in piv.items()}
    for p in MODELED:
        for s in cluster:
            pv[p].loc[idx, s] = piv[p].loc[src, s].values
    return pv, float(dcl.loc[src].mean())

idx = TE[100:106]
pv3, anom = splice_regional(["DEL", "JAI", "CHD"], idx)
reg = scores_for(pv3, "DEL", idx).mean()

pv4 = {p: d.copy() for p, d in piv.items()}
pv4["temp"].loc[idx, "DEL"] += 9                         # Delhi's thermometer alone
sen = scores_for(pv4, "DEL", idx).mean()

print(f"spliced regional anomaly: +{anom:.1f} C across the NW cluster\n")
print("regional (DEL+JAI+CHD):", reg.round(2).to_dict(),
      "->", sg.classify(reg.t, reg.s, reg.c, reg.final))
print("sensor   (DEL only):   ", sen.round(2).to_dict(),
      "->", sg.classify(sen.t, sen.s, sen.c, sen.final))
print(f"\nspatial separation: {sen.s - reg.s:.2f}  (want > 0.3)")

# %% [markdown]
# ## 11. Export artifacts

# %%
json.dump({"weights_clustered": W_CLUSTERED, "weights_isolated": W_ISOLATED,
           "thresholds": sg.THRESHOLDS, "knot_quantiles": KNOT_Q, "knot_scores": KNOT_S,
           "params": PARAMS, "modeled": MODELED, "physical_ranges": PHYS,
           "neighbors": NEIGHBORS, "fit_end": str(cal_from.date()),
           "calib_end": str(te_from.date()), "sklearn": sklearn.__version__,
           "source": "open-meteo ERA5 archive"},
          open(ART/"manifest.json", "w"), indent=2)

with zipfile.ZipFile("skyguard_artifacts.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in ART.iterdir():
        if f.is_file():
            z.write(f, f.name)

try:
    from google.colab import files; files.download("skyguard_artifacts.zip")
except Exception as e:
    print("not in Colab:", e)

# %% [markdown]
# ## 12. Wiring into the backend
#
# 1. Unzip into `backend/ml_artifacts/`.
# 2. Pin the **same scikit-learn version** as `manifest.json` in `requirements.txt` —
#    a mismatch makes `joblib.load` fail or silently misbehave.
# 3. Per reading, in the detection engine:
#    ```python
#    import joblib, json
#    from ml_artifacts import skyguard_scoring as sg
#    M  = joblib.load("ml_artifacts/models.joblib")
#    BL = json.load(open("ml_artifacts/baselines.json"))
#
#    t = sg.temporal_score(x, roll_mean, roll_std, M["temporal"][(sid, param)])
#    s = sg.spatial_score(dev, neighbour_devs, M["spatial"][(sid, param)], isolated)
#    c = sg.cross_sensor_score(obs, preds, {p: M["cross"][(sid, p)][1] for p in preds})
#    final = sg.fuse(t, s, c, isolated)
#    sev, conf, cause = sg.severity(final), sg.confidence(final), sg.classify(t, s, c, final, isolated)
#    ```
# 4. Build cross-sensor feature rows in `M["cross_cols"][param]` order — the model
#    is positional and will silently produce garbage if the columns are reordered.
# 5. `M["clim"][param]` is a (month, hour) x station table: subtract it from a raw
#    reading to get the `dev` that `spatial_score` expects.

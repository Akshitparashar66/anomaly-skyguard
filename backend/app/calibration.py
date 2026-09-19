"""Station-level calibration of the decision statistic.

WHY THIS EXISTS
---------------
The notebook calibrates each channel separately, so "0.40 == a 5% false-alarm
rate" is true *for one parameter's one channel*. The engine then scores a
station by taking the WORST of its four modelled parameters and comparing that
maximum against those same thresholds. Taking a maximum over four roughly
independent tests and keeping the single-test cutoff is the textbook
multiple-comparisons error, and it is not a small one:

    per-parameter temporal  >= 0.40 :  5.7% of clean readings
    station-level (max of 4) >= 0.40 : 16.9%      (Sidak predicts 20.9%)
    per-parameter spatial   >= 0.40 : 10.5%
    station-level spatial            : 47.7%

Measured end to end on untouched ERA5, 24.5% of clean readings were flagged
Suspicious or worse and 63 alerts were raised on data with nothing wrong with
it. A dashboard that cries wolf on a quarter of its readings is worse than no
dashboard, because the operator stops reading it.

The fix is to calibrate the statistic the system actually decides on. This
module measures the clean distribution of the station-level magnitude and
derives knots for it exactly as the notebook does for a single channel, so the
published bands recover their stated meaning:

    0.40 Suspicious = 5% of clean readings     0.70 High = 1%    1.00 = 0.5%

WHICH DATA
----------
The same rule the notebook follows: never calibrate on rows the models trained
on -- residual spread measured on training rows is optimistically small, which
is what floods the dashboard in the first place. The window used is up to 150
days immediately preceding the replay start, cut short if that would reach back
past the models' own fit_end. That is deliberately what a production deployment
does: recalibrate on a trailing window of recent clean observations. Recalibration is therefore a
scheduled operation, not a one-off -- see `build()`'s `days` argument.

Results are cached next to the artifacts and keyed by a fingerprint of the
inputs, so this costs a few seconds once and nothing on subsequent boots.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import hashlib
import json

from . import config

# Percentiles that define the score curve, matching the notebook's KNOT_Q.
KNOT_Q = [50.0, 95.0, 99.0, 99.5]
CACHE_NAME = "calibration.json"


def _fingerprint(csv: Path) -> str:
    """Cheap identity for the inputs. Any change invalidates the cache."""
    st = csv.stat()
    key = (f"{csv.name}:{st.st_size}:{int(st.st_mtime)}"
           f":{config.ROLLING_WINDOW}:{config.MIN_HISTORY}"
           f":{sorted(config.MODELED)}:{config.REPLAY_START}"
           f":{config.NEIGHBOUR_TRUST_MAX}:v5")
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _knots(values) -> list[float]:
    """|statistic| quantiles -> the score curve's x-axis, strictly increasing."""
    import numpy as np
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size < 200:
        return []                       # too little clean data to trust
    k = [float(x) for x in np.percentile(v, KNOT_Q)]
    for i in range(1, len(k)):
        k[i] = max(k[i], k[i - 1] + 1e-6)
    return k


def _fit_end():
    """When the models stopped being fitted, per the artifact manifest."""
    import pandas as pd
    try:
        m = json.loads((config.ARTIFACTS / "manifest.json").read_text())
        return pd.Timestamp(m["fit_end"])
    except (OSError, ValueError, KeyError):
        return None


def build(models: dict[str, Any], csv_path: Path, days: int = 150) -> dict[str, Any]:
    """Measure the clean distribution of the station-level decision statistic.

    The window is the `days` immediately preceding the replay start, bounded at
    both ends by the two rules this module exists to honour:

    * it stops where the replay begins, so the system is never calibrated on the
      very rows it is about to be judged on;
    * it starts no earlier than the models' own fit_end, so it is never
      calibrated on rows they were trained on -- residual spread measured on
      training rows is optimistically small, which is what floods the dashboard.

    Anchoring to REPLAY_START rather than to the end of the archive is what makes
    the replay window configurable at all. Both were the same date only while
    REPLAY_START was left blank; set it, and the old arithmetic calibrated on a
    window the replay was about to play back.
    """
    import numpy as np
    import pandas as pd
    import sys

    sys.path.insert(0, str(config.ARTIFACTS))
    import skyguard_scoring as sg               # noqa: E402

    raw = pd.read_csv(csv_path, parse_dates=["timestamp"],
                      usecols=["timestamp", "station_id", *config.PARAMS])
    # Same cleaning the notebook applies before fitting. Physically impossible
    # values are dropped rather than scored, otherwise a junk row in the archive
    # surfaces as a DATA CORRUPTION verdict that no sensor caused.
    for p, (lo, hi) in config.PHYS.items():
        if p in raw.columns:
            raw.loc[~raw[p].between(lo, hi), p] = np.nan
    raw = raw.drop_duplicates(["station_id", "timestamp"]).sort_values("timestamp")
    piv = {p: raw.pivot(index="timestamp", columns="station_id", values=p)
                 .interpolate(limit=3) for p in config.PARAMS}
    ts = piv["temp"].index

    end = (pd.Timestamp(config.REPLAY_START) if config.REPLAY_START
           else ts.max() - pd.Timedelta(days=30))
    start = end - pd.Timedelta(days=days)
    fit_end = _fit_end()
    if fit_end is not None:
        start = max(start, fit_end)
    mask = (ts > start) & (ts <= end)
    if mask.sum() < 500:
        return {}

    tf = pd.DataFrame(index=ts)
    tf["h_sin"] = np.sin(2 * np.pi * ts.hour / 24)
    tf["h_cos"] = np.cos(2 * np.pi * ts.hour / 24)
    tf["d_sin"] = np.sin(2 * np.pi * ts.dayofyear / 365)
    tf["d_cos"] = np.cos(2 * np.pi * ts.dayofyear / 365)

    clim = models.get("clim", {})
    key = pd.MultiIndex.from_arrays([ts.month, ts.hour])

    def deviation(p: str, s: str):
        tbl = clim.get(p)
        if tbl is None or s not in tbl.columns:
            return None
        return piv[p][s] - tbl[s].reindex(key).to_numpy()

    dev = {p: {s: deviation(p, s) for s in config.STATIONS} for p in config.MODELED}

    # Cross-sensor for every station BEFORE anything spatial, mirroring
    # engine.score_tick. The engine drops a neighbour from the spatial reference
    # while that neighbour's own sensors disagree with each other, so a
    # calibration that averaged every neighbour unconditionally would be
    # describing a statistic the engine never produces -- the same train/serve
    # skew that the replay cleaning and the rolling-window length were fixed for.
    cross_score: dict[tuple[str, str], Any] = {}
    cross_pred: dict[tuple[str, str], Any] = {}
    for s in config.STATIONS:
        for p in config.MODELED:
            entry = models.get("cross", {}).get((s, p))
            if entry is None:
                continue
            model, ck = entry
            cols = models["cross_cols"][p]
            X = pd.concat([pd.DataFrame({q: piv[q][s] for q in config.PARAMS}), tf],
                          axis=1)[cols]
            ok = X.notna().all(1).to_numpy()
            C = np.zeros(len(ts))
            if ok.any():
                pred = model.predict(X[ok])
                resid = piv[p][s].to_numpy()[ok] - pred
                C[ok] = [sg.score_from_knots(v, ck, True) for v in resid]
            cross_score[(s, p)] = C
            cross_pred[(s, p)] = ok

    # Per timestep, which stations are too internally inconsistent to be used as
    # a spatial reference for this parameter.
    untrusted = {k: np.minimum(v, 1.0) > config.NEIGHBOUR_TRUST_MAX
                 for k, v in cross_score.items()}

    param_knots: dict[str, list[float]] = {}
    mag_samples: list[float] = []

    for s in config.STATIONS:
        isolated = not config.NEIGHBORS[s]
        fused: dict[str, Any] = {}
        temporal: dict[str, Any] = {}

        for p in config.MODELED:
            d = dev[p][s]
            if d is None:
                continue

            # -- temporal: rolling z of the climatology-adjusted series.
            # window/min_periods mirror the engine's deque so the calibration
            # describes the statistic the engine actually produces.
            rm = d.rolling(config.ROLLING_WINDOW,
                           min_periods=config.MIN_HISTORY).mean().shift(1)
            rs = d.rolling(config.ROLLING_WINDOW,
                           min_periods=config.MIN_HISTORY).std().shift(1).replace(0, np.nan)
            z = (d - rm) / rs
            tk = models["temporal"].get((s, p))
            T = np.array([sg.score_from_knots(v, tk, True) if np.isfinite(v) else 0.0
                          for v in z.to_numpy()]) if tk else np.zeros(len(ts))

            # -- spatial, against trustworthy neighbours only
            nb = [n for n in config.NEIGHBORS[s] if dev[p][n] is not None]
            sk = models["spatial"].get((s, p))
            if isolated or not nb or not sk:
                S = np.full(len(ts), 0.5)
            else:
                D = np.column_stack([dev[p][n].to_numpy() for n in nb])
                # A neighbour counts this timestep only if its own sensors agree.
                M = np.column_stack([~untrusted.get((n, p), np.zeros(len(ts), bool))
                                     for n in nb]) & np.isfinite(D)
                k = M.sum(axis=1)
                ref = np.divide(np.where(M, D, 0.0).sum(axis=1), np.maximum(k, 1),
                                dtype=float)
                r = d.to_numpy() - ref
                S = np.array([sg.score_from_knots(v, sk, True) if np.isfinite(v)
                              else 0.5 for v in r])
                # No usable neighbour -> the engine falls back to the neutral 0.5.
                S[k == 0] = 0.5

            # -- cross-sensor (computed above, shared with the vetting)
            C = cross_score.get((s, p), np.zeros(len(ts)))

            F = np.array([sg.fuse(a, b, c, isolated, clamp_result=False)
                          for a, b, c in zip(T, S, C)])
            # The per-parameter statistic is the fused score lifted by its own
            # temporal channel. The lift is what keeps a genuine regional event
            # reachable: its spatial and cross channels are near zero by
            # definition, so the fused score alone caps out low and the verdict
            # for real weather becomes unreachable.
            fused[p] = np.maximum(F, T)
            temporal[p] = T
            pk = _knots(fused[p][mask])
            if pk:
                param_knots[f"{s}|{p}"] = pk

        if not fused:
            continue
        # Station statistic = the worst parameter AFTER each parameter is put on
        # its own calibrated scale. Calibrating per-parameter first matters: the
        # four parameters do not have interchangeable residual spreads, so an
        # uncalibrated max is dominated by whichever sensor happens to be
        # noisiest rather than by whichever is most unusual for itself.
        cal_cols = []
        for p, raw in fused.items():
            pk = param_knots.get(f"{s}|{p}")
            cal_cols.append(np.array([sg.score_from_knots(v, pk, True) for v in raw])
                            if pk else raw)
        mag_samples.extend(np.vstack(cal_cols).max(axis=0)[mask].tolist())

    out = {
        "magnitude_knots": _knots(mag_samples),
        "param_knots": param_knots,
        "window": {"from": str(ts[mask][0]), "to": str(ts[mask][-1]),
                   "hours": int(mask.sum())},
        "fingerprint": _fingerprint(csv_path),
    }
    return out


def load_or_build(models: dict[str, Any], csv_path: Path | None = None,
                  force: bool = False) -> dict[str, Any]:
    """Cached entry point. Returns {} when calibration is not possible, in which
    case the engine keeps the raw statistic and says so at startup."""
    csv_path = Path(csv_path or config.REPLAY_CSV)
    cache = config.ARTIFACTS / CACHE_NAME
    if not csv_path.exists():
        return {}

    if cache.exists() and not force:
        try:
            data = json.loads(cache.read_text())
            if data.get("fingerprint") == _fingerprint(csv_path):
                return data
        except (OSError, ValueError):
            pass

    data = build(models, csv_path)
    if data.get("magnitude_knots"):
        try:
            cache.write_text(json.dumps(data, indent=1))
        except OSError:
            pass
    return data

"""Revenue-growth baselines with walk-forward validation.

Each estimator predicts next-year revenue growth using only data available at that time.
Backtests walk forward through the company's own history (no random splits, no look-ahead),
and the ensemble weights estimators by inverse backtest error.

A pooled LightGBM panel model (all companies analysed so far, walk-forward by fiscal year) joins the
ensemble once enough company-years have been collected; with ~10 years per company a single-company
GBM would just memorise noise, so it is deliberately not used per company.
"""
from __future__ import annotations

import logging
import math

import numpy as np

from ..util import clamp, ok

log = logging.getLogger("forecast.ml")

MIN_PANEL_ROWS = 120


def _growths(sales: list) -> list[float | None]:
    return [(b / a - 1) if ok(a) and ok(b) and a > 0 else None for a, b in zip(sales, sales[1:])]


# --------------------------------------------------------------------------- single-company estimators

def est_hist_cagr(g: list, **_) -> float | None:
    v = [x for x in g if ok(x)]
    if len(v) < 2:
        return None
    g3 = np.mean(v[-3:])
    g5 = np.mean(v[-5:])
    return float(0.6 * g3 + 0.4 * g5)


def est_mean_reversion(g: list, long_run: float = 0.08, **_) -> float | None:
    v = [x for x in g if ok(x)]
    if len(v) < 2:
        return None
    recent = 0.5 * v[-1] + 0.5 * np.mean(v[-3:])
    return float(0.55 * recent + 0.45 * long_run)


def est_damped_trend(g: list, sales: list | None = None, **_) -> float | None:
    """Holt's damped trend on log revenue; parameters chosen by in-sample one-step SSE."""
    s = [x for x in (sales or []) if ok(x) and x > 0]
    if len(s) < 5:
        return None
    y = np.log(np.array(s, dtype=float))
    best = None
    for alpha in (0.3, 0.5, 0.7, 0.9):
        for beta in (0.1, 0.2, 0.4):
            phi = 0.9
            level, trend = y[0], y[1] - y[0]
            sse = 0.0
            for t in range(1, len(y)):
                pred = level + phi * trend
                sse += (y[t] - pred) ** 2
                new_level = alpha * y[t] + (1 - alpha) * (level + phi * trend)
                trend = beta * (new_level - level) + (1 - beta) * phi * trend
                level = new_level
            if best is None or sse < best[0]:
                best = (sse, phi * trend)
    return float(math.exp(best[1]) - 1)


def est_momentum(g: list, ttm_growth: float | None = None, **_) -> float | None:
    if ok(ttm_growth):
        v = [x for x in g if ok(x)]
        anchor = np.mean(v[-3:]) if v else ttm_growth
        return float(0.6 * ttm_growth + 0.4 * anchor)
    return None


ESTIMATORS = {
    "historical_cagr": est_hist_cagr,
    "mean_reversion": est_mean_reversion,
    "damped_trend": est_damped_trend,
    "recent_momentum": est_momentum,
}


def walk_forward(sales: list, long_run: float, min_train: int = 5) -> dict:
    """1-step-ahead walk-forward backtest of each estimator on the company's own revenue history."""
    g = _growths(sales)
    results = {}
    for name, fn in ESTIMATORS.items():
        if name == "recent_momentum":
            continue  # needs quarterly data that is not available historically
        errs = []
        for t in range(min_train, len(g)):
            if not ok(g[t]):
                continue
            pred = fn(g[:t], long_run=long_run, sales=sales[: t + 1])
            if ok(pred):
                errs.append(pred - g[t])
        if errs:
            e = np.array(errs)
            results[name] = {"n": len(errs), "mae": float(np.abs(e).mean()), "bias": float(e.mean()),
                             "rmse": float(np.sqrt((e ** 2).mean()))}
    return results


# --------------------------------------------------------------------------- panel model

def _panel_rows(datasets: list[dict]) -> list[tuple[list[float], float, int]]:
    rows = []
    for ds in datasets:
        A = ds.get("annual", {})
        sales, opm, roce = A.get("sales", []), A.get("opm", []), A.get("roce", [])
        ends = ds.get("period_ends", [])
        g = _growths(sales)
        for t in range(3, len(g)):
            if not all(ok(x) for x in (g[t], g[t - 1], g[t - 2], g[t - 3])):
                continue
            o1 = opm[t] if t < len(opm) and ok(opm[t]) else 0.0
            o0 = opm[t - 1] if ok(opm[t - 1]) else o1
            rc = roce[t] if t < len(roce) and ok(roce[t]) else 0.0
            size = math.log(sales[t]) if ok(sales[t]) and sales[t] > 0 else 0.0
            year = int(str(ends[t + 1])[:4]) if t + 1 < len(ends) else 0
            rows.append(([g[t - 1], g[t - 2], g[t - 3], o1, o1 - o0, rc, size,
                          1.0 if ds.get("country") == "IN" else 0.0], g[t], year))
    return rows


def panel_model(datasets: list[dict]):
    """Train LightGBM on pooled company-years. Returns (predict_fn, backtest) or (None, reason)."""
    rows = _panel_rows(datasets)
    if len(rows) < MIN_PANEL_ROWS:
        return None, f"panel model inactive: {len(rows)} company-years collected (needs {MIN_PANEL_ROWS})"
    try:
        import lightgbm as lgb
    except Exception as exc:  # noqa: BLE001
        return None, f"lightgbm unavailable ({exc.__class__.__name__})"
    X = np.array([r[0] for r in rows], dtype=float)
    y = np.clip(np.array([r[1] for r in rows], dtype=float), -0.5, 1.5)  # trim extreme base effects
    years = np.array([r[2] for r in rows])
    # Native LightGBM API: the LGBMRegressor wrapper needs scikit-learn, which may be unavailable.
    params = {"objective": "regression_l1", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 10,
              "feature_fraction": 0.9, "verbose": -1, "seed": 7}

    def fit(Xt, yt):
        return lgb.train(params, lgb.Dataset(Xt, label=yt), num_boost_round=200)

    try:
        # walk-forward: train on years < Y, test on Y, for the last 4 years
        errs = []
        for Y in sorted(set(years))[-4:]:
            tr, te = years < Y, years == Y
            if tr.sum() < 60 or te.sum() == 0:
                continue
            errs.extend((fit(X[tr], y[tr]).predict(X[te]) - y[te]).tolist())
        model = fit(X, y)
    except Exception as exc:  # noqa: BLE001 - optional model: never break the analysis
        log.warning("panel model training failed: %s", exc)
        return None, f"panel model unavailable ({exc.__class__.__name__})"
    bt = {"n": len(errs), "mae": float(np.abs(errs).mean()) if errs else None, "rows": len(rows)}

    def predict(ds: dict) -> float | None:
        A = ds["annual"]
        g = _growths(A["sales"])
        if len(g) < 3 or not all(ok(x) for x in g[-3:]):
            return None
        opm = A["opm"]
        o1 = opm[-1] if ok(opm[-1]) else 0.0
        o0 = opm[-2] if len(opm) > 1 and ok(opm[-2]) else o1
        rc = A["roce"][-1] if ok(A["roce"][-1]) else 0.0
        size = math.log(A["sales"][-1]) if ok(A["sales"][-1]) and A["sales"][-1] > 0 else 0.0
        x = np.array([[g[-1], g[-2], g[-3], o1, o1 - o0, rc, size, 1.0 if ds["country"] == "IN" else 0.0]])
        return float(model.predict(x)[0])

    return predict, bt


# --------------------------------------------------------------------------- ensemble

def ensemble(ds: dict, long_run: float, ttm_growth: float | None, panel=None) -> dict:
    sales = ds["annual"]["sales"]
    g = _growths(sales)
    estimates = {}
    for name, fn in ESTIMATORS.items():
        val = fn(g, long_run=long_run, sales=sales, ttm_growth=ttm_growth)
        if ok(val):
            estimates[name] = clamp(val, -0.3, 0.6)
    bt = walk_forward(sales, long_run)
    panel_note = None
    if panel is not None:
        predict, info = panel
        if predict:
            try:
                p = predict(ds)
            except Exception as exc:  # noqa: BLE001
                p, panel_note = None, f"panel model prediction failed ({exc.__class__.__name__})"
            if ok(p):
                estimates["panel_lightgbm"] = clamp(p, -0.3, 0.6)
                bt["panel_lightgbm"] = info
        else:
            panel_note = info

    weights = {}
    for name in estimates:
        mae = (bt.get(name) or {}).get("mae")
        weights[name] = 1.0 / ((mae if ok(mae) else 0.12) + 0.02)
    tot = sum(weights.values()) or 1.0
    weights = {k: v / tot for k, v in weights.items()}
    point = sum(estimates[k] * weights[k] for k in estimates) if estimates else long_run
    maes = [v["mae"] for v in bt.values() if isinstance(v, dict) and ok(v.get("mae"))]
    sigma = float(np.median(maes) * 1.25) if maes else 0.1  # MAE -> approx. std
    return {
        "point": float(point),
        "estimates": estimates,
        "weights": weights,
        "backtest": bt,
        "sigma": sigma,
        "interval_80": [float(point - 1.28 * sigma), float(point + 1.28 * sigma)],
        "panel_note": panel_note,
        "method": "inverse-MAE weighted ensemble; walk-forward 1-year-ahead backtest",
    }

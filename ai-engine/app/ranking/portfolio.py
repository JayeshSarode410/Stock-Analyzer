"""Concentration weights for a shortlist: mean-variance with position caps.

Uses CVXPY when importable; otherwise SciPy SLSQP solves the same problem. Expected returns come
from valuation (median simulated value vs price) and are shrunk toward the cross-sectional mean
because they are very uncertain. This is illustrative research output, not a trade instruction.
"""
from __future__ import annotations

import numpy as np

from ..util import ok


def _cov(ids: list[str], returns: dict[str, dict]) -> np.ndarray | None:
    series = [returns.get(i) or {} for i in ids]
    common = set.intersection(*[set(s) for s in series]) if all(series) else set()
    if len(common) < 120:
        return None
    dates = sorted(common)
    X = np.array([[s[d] for d in dates] for s in series])
    return np.cov(X) * 252


def optimise(ids: list[str], exp_returns: list[float | None], returns: dict[str, dict],
             min_w: float = 0.10, max_w: float = 0.35, risk_aversion: float = 3.0) -> dict:
    n = len(ids)
    if n == 0:
        return {"weights": {}, "method": "none"}
    mu = np.array([e if ok(e) else np.nan for e in exp_returns], dtype=float)
    fill = np.nanmean(mu) if np.isfinite(np.nanmean(mu)) else 0.08
    mu = np.where(np.isfinite(mu), mu, fill)
    mu = 0.5 * mu + 0.5 * mu.mean()  # shrinkage
    cov = _cov(ids, returns)
    method_note = ""
    if cov is None:
        vol = 0.30
        cov = np.eye(n) * vol ** 2 * 0.7 + np.full((n, n), vol ** 2 * 0.3)
        method_note = " (insufficient overlapping price history: assumed 30% vol, 0.3 correlation)"
    lo, hi = (min_w, max_w) if n * min_w <= 1 <= n * max_w else (0.0, 1.0)
    w = None
    method = "cvxpy"
    try:
        import cvxpy as cp

        x = cp.Variable(n)
        prob = cp.Problem(cp.Maximize(mu @ x - risk_aversion / 2 * cp.quad_form(x, cp.psd_wrap(cov))),
                          [cp.sum(x) == 1, x >= lo, x <= hi])
        prob.solve()
        if x.value is not None:
            w = np.array(x.value).ravel()
    except Exception:  # noqa: BLE001 - cvxpy missing or blocked; fall back
        method = "scipy-slsqp"
    if w is None:
        from scipy.optimize import minimize

        res = minimize(lambda x: -(mu @ x - risk_aversion / 2 * x @ cov @ x), np.full(n, 1 / n),
                       bounds=[(lo, hi)] * n, constraints=[{"type": "eq", "fun": lambda x: x.sum() - 1}], method="SLSQP")
        w = res.x if res.success else np.full(n, 1 / n)
        method = "scipy-slsqp" if res.success else "equal-weight (optimiser failed)"
    w = np.clip(w, 0, 1)
    w = w / w.sum()
    port_ret = float(mu @ w)
    port_vol = float(np.sqrt(w @ cov @ w))
    return {"weights": {i: round(float(x), 4) for i, x in zip(ids, w)},
            "expected_return_shrunk": port_ret, "volatility": port_vol,
            "constraints": {"min_weight": lo, "max_weight": hi, "risk_aversion": risk_aversion},
            "method": method + method_note,
            "disclaimer": ("Illustrative mean-variance weights from uncertain model estimates. A five-stock portfolio is "
                           "concentrated; it does not guarantee low risk or returns.")}

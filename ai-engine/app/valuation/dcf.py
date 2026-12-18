"""Damodaran-style valuation: cost of capital, FCFF DCF, residual income (financials),
reverse DCF, sensitivity tables and Monte Carlo. All calculations are reproducible from the
returned `inputs` block.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import brentq

from ..config import settings
from ..util import clamp, div, last_ok, mean, ok

# Unlevered betas by industry keyword (approximate, from Damodaran's industry datasets)
UNLEVERED_BETAS = [
    (("software", "it services", "computers", "internet"), 1.05),
    (("bank", "finance", "nbfc", "insurance", "financial"), 0.85),
    (("pharma", "drug", "healthcare", "hospital"), 0.90),
    (("fmcg", "consumer", "food", "beverage", "personal products", "tobacco"), 0.70),
    (("cable", "electrical", "capital goods", "engineering", "industrial", "machinery"), 0.95),
    (("auto", "vehicle", "tyre"), 0.95),
    (("cement", "steel", "metal", "mining", "chemical", "commodity"), 1.05),
    (("power", "utility", "gas distribution"), 0.65),
    (("telecom",), 0.75),
    (("real estate", "construction", "infra"), 1.10),
    (("retail", "apparel", "textile"), 0.95),
    (("semiconductor", "electronic"), 1.25),
]

# Synthetic rating spreads by interest coverage (large non-financial firms)
SPREADS = [(8.5, 0.0059), (6.5, 0.0078), (5.5, 0.0098), (4.25, 0.0108), (3.0, 0.0122), (2.5, 0.0156),
           (2.25, 0.0200), (2.0, 0.0240), (1.75, 0.0351), (1.5, 0.0421), (1.25, 0.0515), (0.8, 0.0820),
           (0.65, 0.0864), (0.2, 0.1134), (-1e9, 0.1512)]


def _beta_u(ds: dict) -> float:
    text = f"{ds.get('sector') or ''} {ds.get('industry') or ''}".lower()
    for keys, b in UNLEVERED_BETAS:
        if any(k in text for k in keys):
            return b
    return 1.0


def cost_of_capital(ds: dict, diag: dict, ov: dict) -> dict:
    country = ds["country"]
    rf = float(ov.get("risk_free", settings.RF_INDIA if country == "IN" else settings.RF_US))
    erp = float(ov.get("equity_risk_premium", settings.ERP_MATURE + (settings.CRP_INDIA if country == "IN" else 0.0)))
    tax = 0.252 if country == "IN" else 0.21
    A = ds["annual"]
    debt = last_ok(A["borrowings"]) or 0.0
    mcap = ds["market"].get("market_cap")
    equity_val = mcap if ok(mcap) and mcap > 0 else (last_ok(A["equity"]) or 1.0)
    de = debt / equity_val if equity_val > 0 else 0.0
    bu = _beta_u(ds)
    if ds.get("is_financial"):
        # banks: debt is raw material, not financing - use an equity beta and value equity directly
        de, debt = 0.0, 0.0
    beta = float(ov["beta"]) if ok(ov.get("beta")) else bu * (1 + (1 - tax) * de)
    ke = rf + beta * erp
    cov = diag["balance"].get("interest_coverage")
    spread = next(s for lim, s in SPREADS if (cov if ok(cov) else 12) >= lim)
    kd = rf + spread + (settings.CRP_INDIA * 0.5 if country == "IN" else 0.0)
    wd = debt / (debt + equity_val) if (debt + equity_val) > 0 else 0.0
    wacc = ke * (1 - wd) + kd * (1 - tax) * wd
    if ok(ov.get("wacc")):
        wacc = float(ov["wacc"])
    return {"risk_free": rf, "equity_risk_premium": erp, "unlevered_beta": bu, "levered_beta": beta,
            "cost_of_equity": ke, "pre_tax_cost_of_debt": kd, "debt_weight": wd, "marginal_tax": tax,
            "wacc": wacc, "wacc_overridden": ok(ov.get("wacc"))}


def _core_inputs(ds: dict, diag: dict, fc: dict, coc: dict, ov: dict) -> dict:
    A = ds["annual"]
    sales0 = last_ok(A["sales"])
    debt = last_ok(A["borrowings"]) or 0.0
    cash = last_ok(A.get("cash_investments", [])) or 0.0
    ic = (last_ok(A["equity"]) or 0.0) + debt - cash
    s2c = clamp(sales0 / ic, 0.6, 6.0) if ic > 0 else 2.5
    if ok(ov.get("sales_to_capital")):
        s2c = float(ov["sales_to_capital"])
    g_term_default = settings.TERMINAL_GROWTH_INDIA if ds["country"] == "IN" else settings.TERMINAL_GROWTH_US
    g_term = float(ov.get("terminal_growth", g_term_default))
    g_term = min(g_term, coc["risk_free"])  # Damodaran: stable growth cannot exceed the risk-free rate
    roce5 = diag["returns"].get("roce_5y_avg")
    roic_t = float(ov["terminal_roic"]) if ok(ov.get("terminal_roic")) else (
        clamp(roce5 * 0.75, coc["wacc"], coc["wacc"] + 0.06) if ok(roce5) else coc["wacc"] + 0.02)
    return {"sales0": sales0, "debt": debt, "cash": cash, "sales_to_capital": s2c, "terminal_growth": g_term,
            "terminal_roic": roic_t, "shares": ds["market"].get("shares_out") or last_ok(A["shares"]),
            "tax": coc["marginal_tax"]}


def _paths(fc_rows: dict, g_term: float, n: int = 10):
    g5 = list(fc_rows["sales_growth"])
    m5 = [x if ok(x) else 0.0 for x in fc_rows["ebit_margin"]]
    g_last = g5[-1]
    g = g5 + [g_last + (g_term - g_last) * (i / 5.0) for i in range(1, n - 4)]
    m = m5 + [m5[-1]] * (n - 5)
    return np.array(g[:n]), np.array(m[:n])


def fcff_value(inp: dict, g: np.ndarray, m: np.ndarray, wacc, g_term) -> dict:
    """Vectorised over leading axis when g/m/wacc/g_term are arrays of shape (k,10)/(k,)."""
    g = np.atleast_2d(g)
    m = np.atleast_2d(m)
    wacc = np.atleast_1d(wacc).astype(float)
    g_term = np.atleast_1d(g_term).astype(float)
    k, n = g.shape
    sales = inp["sales0"] * np.cumprod(1 + g, axis=1)
    prev = np.concatenate([np.full((k, 1), inp["sales0"]), sales[:, :-1]], axis=1)
    ebit_at = sales * m * (1 - inp["tax"])
    reinvest = (sales - prev) / inp["sales_to_capital"]
    fcff = ebit_at - reinvest
    disc = (1 + wacc[:, None]) ** np.arange(1, n + 1)
    pv = (fcff / disc).sum(axis=1)
    sales_t1 = sales[:, -1] * (1 + g_term)
    ebit_t1 = sales_t1 * m[:, -1] * (1 - inp["tax"])
    reinv_rate = np.clip(g_term / inp["terminal_roic"], 0, 0.9)
    fcff_t1 = ebit_t1 * (1 - reinv_rate)
    spread = np.maximum(wacc - g_term, 0.01)
    tv = fcff_t1 / spread
    pv_tv = tv / disc[:, -1]
    ev = pv + pv_tv
    equity = ev - inp["debt"] + inp["cash"]
    per_share = equity / inp["shares"] if ok(inp["shares"]) and inp["shares"] else np.full(k, np.nan)
    return {"pv_fcff": pv, "pv_terminal": pv_tv, "ev": ev, "equity": equity, "per_share": per_share,
            "terminal_share": pv_tv / np.where(ev == 0, np.nan, ev), "fcff": fcff, "sales": sales}


def residual_income(ds: dict, fc: dict, coc: dict, ov: dict, scenario: str = "base") -> dict:
    A = ds["annual"]
    ke = coc["cost_of_equity"]
    g_term = min(float(ov.get("terminal_growth", settings.TERMINAL_GROWTH_INDIA if ds["country"] == "IN" else settings.TERMINAL_GROWTH_US)), coc["risk_free"])
    rows = fc["scenarios"][scenario]["rows"]
    bv = last_ok(A["equity"]) or 0.0
    bv0 = bv
    pv = 0.0
    for t, (pat, eq) in enumerate(zip(rows["pat"], rows["equity"]), start=1):
        ri = pat - ke * bv
        pv += ri / (1 + ke) ** t
        bv = eq
    roe_last = rows["roe"][-1] or 0.0
    ri_term = (roe_last - ke) * bv * 0.7  # excess returns fade
    tv = ri_term / max(ke - g_term, 0.01)
    pv_tv = tv / (1 + ke) ** 5
    equity = bv0 + pv + pv_tv
    shares = ds["market"].get("shares_out") or last_ok(A["shares"])
    return {"method": "residual_income", "equity_value": equity, "per_share": div(equity, shares),
            "pv_residual_income": pv, "pv_terminal": pv_tv, "book_value": bv0, "cost_of_equity": ke}


MC_VERSION = "mc2"      # bump when the simulation changes: saved analyses are then brought up to date when opened
MAX_SALES_ERROR = 0.35  # yearly; one freak year in a company's past must not widen every year of its future


def simulate(ds: dict, fc: dict, inp: dict, coc: dict, price: float | None, runs: int = 4000) -> dict | None:
    """Range of values when sales, margin, WACC and terminal growth differ from the base case.

    Sales miss the forecast by an independent, multiplicative error in each of the five forecast years - the same
    assumption as the 80% band on the forecast chart - so errors partly cancel out and the middle of the range stays on
    the base case. (Version 1 repeated one error every year for ten years, which gave absurd upper values.)
    """
    rng = np.random.default_rng(42)
    g, m = _paths(fc["scenarios"]["base"]["rows"], inp["terminal_growth"])
    sales_error = np.zeros((runs, len(g)))
    sales_error[:, :5] = rng.normal(0, min(fc["ml"]["sigma"], MAX_SALES_ERROR), (runs, 5))
    opm = ds["annual"]["opm"]
    swings = [abs(a - b) for a, b in zip(opm[-6:], opm[-5:]) if ok(a) and ok(b)]
    margin_sd = clamp(float(np.median(swings)) if swings else 0.02, 0.01, 0.10)
    w = np.clip(rng.normal(coc["wacc"], 0.01, runs), 0.05, 0.25)
    gt = np.minimum(rng.uniform(inp["terminal_growth"] - 0.01, inp["terminal_growth"] + 0.005, runs), w - 0.01)
    growth = (1 + g[None, :]) * np.exp(sales_error) - 1
    margin = np.clip(m[None, :] + rng.normal(0, margin_sd, runs)[:, None], -0.2, 0.8)
    vals = fcff_value(inp, growth, margin, w, gt)["per_share"]
    vals = vals[np.isfinite(vals)]
    if not len(vals):
        return None
    counts, edges = np.histogram(vals, bins=30, range=tuple(np.percentile(vals, (2, 98))))   # the chart skips the extreme 2% at each end
    return {"model": MC_VERSION, "runs": int(len(vals)),
            "percentiles": {f"p{q}": float(np.percentile(vals, q)) for q in (5, 10, 25, 50, 75, 90, 95)},
            "prob_above_price": float((vals > price).mean()) if ok(price) else None,
            "histogram": {"counts": counts.tolist(), "edges": edges.tolist()},
            "varied": ["sales growth in each of the next 5 years", "EBIT margin", "WACC ±1%", "terminal growth"]}


def value(ds: dict, diag: dict, fc: dict, ov: dict | None = None, mc_runs: int = 4000) -> dict:
    ov = ov or {}
    coc = cost_of_capital(ds, diag, ov)
    price = ov.get("price") if ok(ov.get("price")) else ds["market"].get("price")
    out = {"cost_of_capital": coc, "price": price, "currency": ds["currency"], "warnings": []}

    if ds.get("is_financial"):
        res = {sc: residual_income(ds, fc, coc, ov, sc) for sc in ("bear", "base", "bull")}
        out["method"] = "Residual income (excess return on book value) - appropriate for banks/financials"
        out["scenarios"] = {sc: {"per_share": r["per_share"], "equity_value": r["equity_value"]} for sc, r in res.items()}
        out["detail"] = res["base"]
        base_ps = res["base"]["per_share"]
    else:
        inp = _core_inputs(ds, diag, fc, coc, ov)
        out["inputs"] = inp
        out["method"] = "FCFF DCF, 10 years (5 explicit + 5 fade), reinvestment via sales-to-capital"
        scen = {}
        for sc in ("bear", "base", "bull"):
            g, m = _paths(fc["scenarios"][sc]["rows"], inp["terminal_growth"])
            v = fcff_value(inp, g, m, coc["wacc"], inp["terminal_growth"])
            scen[sc] = {"per_share": float(v["per_share"][0]), "equity_value": float(v["equity"][0]),
                        "ev": float(v["ev"][0]), "terminal_share": float(v["terminal_share"][0]),
                        "pv_fcff": float(v["pv_fcff"][0]), "pv_terminal": float(v["pv_terminal"][0])}
            if sc == "base":
                out["fcff_path"] = [float(x) for x in v["fcff"][0]]
        out["scenarios"] = scen
        base_ps = scen["base"]["per_share"]
        if scen["base"]["terminal_share"] > 0.75:
            out["warnings"].append(f"Terminal value is {scen['base']['terminal_share']:.0%} of enterprise value - "
                                   "valuation is highly sensitive to long-run assumptions")

        # sensitivity: WACC x terminal growth
        g, m = _paths(fc["scenarios"]["base"]["rows"], inp["terminal_growth"])
        waccs = [coc["wacc"] + d for d in (-0.02, -0.01, 0.0, 0.01, 0.02)]
        gts = [inp["terminal_growth"] + d for d in (-0.01, -0.005, 0.0, 0.005)]
        grid = [[float(fcff_value(inp, g, m, w, gt)["per_share"][0]) for gt in gts] for w in waccs]
        out["sensitivity_wacc_growth"] = {"wacc": waccs, "terminal_growth": gts, "values": grid}
        # growth multiplier x margin delta
        gm = [0.6, 0.8, 1.0, 1.2, 1.4]
        md = [-0.03, -0.015, 0.0, 0.015, 0.03]
        grid2 = [[float(fcff_value(inp, g * a, m + b, coc["wacc"], inp["terminal_growth"])["per_share"][0]) for b in md] for a in gm]
        out["sensitivity_growth_margin"] = {"growth_multiplier": gm, "margin_delta": md, "values": grid2}

        # reverse DCF: constant growth for 5 years (then fade) that justifies today's price
        if ok(price) and price > 0:
            m_now = float(m[0])

            def gap(x):
                gg = np.array([x] * 5 + [x + (inp["terminal_growth"] - x) * (i / 5) for i in range(1, 6)])
                return float(fcff_value(inp, gg, np.full(10, m_now), coc["wacc"], inp["terminal_growth"])["per_share"][0]) - price

            try:
                implied = brentq(gap, -0.3, 0.9, maxiter=200)
                out["reverse_dcf"] = {"implied_growth_5y": implied, "at_ebit_margin": m_now,
                                      "model_base_growth_5y": fc["scenarios"]["base"]["cagr_5y"]["sales"],
                                      "interpretation": ("Market price implies revenue growth of {:.1%}/yr for 5 years at the "
                                                         "current EBIT margin of {:.1%}.").format(implied, m_now)}
            except ValueError:
                out["reverse_dcf"] = {"implied_growth_5y": None,
                                      "interpretation": "No growth rate between -30% and 90% reconciles the DCF to the price."}

        mc = simulate(ds, fc, inp, coc, price, mc_runs)
        if mc:
            out["monte_carlo"] = mc

    out["intrinsic_value_per_share"] = base_ps
    if ok(price) and ok(base_ps) and price > 0:
        out["margin_of_safety"] = base_ps / price - 1
        out["upside_bear"] = div(out["scenarios"]["bear"]["per_share"], price) - 1 if ok(out["scenarios"]["bear"]["per_share"]) else None
        out["upside_bull"] = div(out["scenarios"]["bull"]["per_share"], price) - 1 if ok(out["scenarios"]["bull"]["per_share"]) else None
    else:
        out["margin_of_safety"] = None
        if not ok(price):
            out["warnings"].append("No market price available; margin of safety not computed")
    return out

"""Deterministic five-year driver model producing bear / base / bull financial forecasts.

Revenue[t] = Revenue[t-1] * (1 + g[t])
EBITDA[t]  = Revenue[t] * margin[t]                (operating leverage modelled via margin path)
EBIT[t]    = EBITDA[t] - D&A[t]
PAT[t]     = (EBIT[t] - Interest[t] + OtherIncome[t]) * (1 - tax)
EPS[t]     = PAT[t] / DilutedShares[t]
OCF[t]     = PAT[t] + D&A[t] - dWC[t];  FCF = OCF - Capex;  FCFF = EBIT(1-t) + D&A - Capex - dWC

The LLM never produces these numbers. User assumptions arrive as explicit, labelled overrides.
"""
from __future__ import annotations

from ..config import settings
from ..util import cagr, clamp, div, last_ok, mean, ok, stdev, vals
from . import ml

SCENARIOS = ("bear", "base", "bull")


def _next_fy(labels: list[str], n: int) -> list[str]:
    lastlbl = labels[-1] if labels else "FY2026"
    prefix, year = lastlbl[:2], int(lastlbl[2:])
    return [f"{prefix}{year + i}E" for i in range(1, n + 1)]


def _as_path(v, n=5):
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        vv = [float(x) for x in v][:n]
        return vv + [vv[-1]] * (n - len(vv)) if vv else None
    return [float(v)] * n


def build(ds: dict, diag: dict, overrides: dict | None = None, panel=None) -> dict:
    ov = overrides or {}
    A = ds["annual"]
    country = ds["country"]
    long_run = settings.LONG_RUN_GROWTH_INDIA if country == "IN" else settings.LONG_RUN_GROWTH_US
    ttm_g = diag["growth"]["quarterly"].get("sales_ttm_growth")
    ens = ml.ensemble(ds, long_run, ttm_g, panel)

    assumptions = []

    def note(name, value, source, detail=""):
        assumptions.append({"name": name, "value": value, "source": source, "detail": detail})

    g1 = clamp(ens["point"], -0.15, 0.45)
    note("revenue_growth_year1", round(g1, 4), "model", ens["method"])
    note("long_run_growth", long_run, "config", "nominal GDP-like growth the forecast fades toward")

    user_g = _as_path(ov.get("revenue_growth"))
    if user_g:
        note("revenue_growth_path", user_g, "user", "user assumption override (unverified)")

    sales0 = last_ok(A["sales"])
    if not ok(sales0) or sales0 <= 0:
        raise ValueError("No revenue history to forecast from")

    opm_latest = last_ok(A["opm"]) or 0.0
    opm_avg5 = mean(A["opm"][-5:]) or opm_latest
    opm_sd = stdev(A["opm"][-10:]) or 0.02
    base_target = 0.5 * opm_latest + 0.5 * opm_avg5
    if g1 > 0.12:
        base_target += min(0.02, (g1 - 0.12) * 0.1)  # operating leverage for fast growers
    user_margin = ov.get("ebitda_margin")
    if ok(user_margin):
        base_target = float(user_margin)
        note("ebitda_margin_target", base_target, "user", "user assumption override (unverified)")
    else:
        note("ebitda_margin_target", round(base_target, 4), "model", "blend of latest and 5y average + operating leverage")

    da_pct = mean([div(d, s) for d, s in zip(A["depreciation"][-3:], A["sales"][-3:])]) or 0.03
    oi_pct = mean([div(o, s) for o, s in zip(A["other_income"][-3:], A["sales"][-3:])]) or 0.0
    if ds.get("is_financial"):
        oi_pct = 0.0
    tax = mean([t for t in A["tax_rate"][-3:] if ok(t) and 0 < t < 0.6])
    tax = clamp(tax if ok(tax) else (0.252 if country == "IN" else 0.21), 0.12, 0.40)
    if ok(ov.get("tax_rate")):
        tax = float(ov["tax_rate"])
        note("tax_rate", tax, "user")
    else:
        note("tax_rate", round(tax, 4), "model", "3-year average effective rate")
    capex_pct = mean([div(c, s) for c, s in zip(A["capex"][-5:], A["sales"][-5:]) if ok(c)]) or da_pct
    capex_pct = max(capex_pct, da_pct * 0.8)
    if ok(ov.get("capex_pct_sales")):
        capex_pct = float(ov["capex_pct_sales"])
        note("capex_pct_sales", capex_pct, "user")
    else:
        note("capex_pct_sales", round(capex_pct, 4), "model", "5-year average capex / sales")
    wc_days = last_ok(A["wc_days"])
    wc_ratio = clamp((wc_days or 30) / 365.0, -0.2, 0.6)
    interest0 = last_ok(A["interest"]) or 0.0
    payout = clamp(mean(A["payout"][-3:]) or 0.2, 0.0, 1.0)
    shares0 = (ds["market"].get("shares_out") or last_ok(A["shares"]))
    dilution = clamp(diag.get("dilution_cagr") or 0.0, 0.0, 0.03)
    if ok(ov.get("annual_dilution")):
        dilution = float(ov["annual_dilution"])
        note("annual_dilution", dilution, "user")
    equity0 = last_ok(A["equity"]) or 0.0
    debt0 = last_ok(A["borrowings"]) or 0.0
    cash0 = last_ok(A.get("cash_investments", [])) or 0.0
    pat_margin_hist = mean([div(p, s) for p, s in zip(A["net_profit"][-3:], A["sales"][-3:])]) or 0.1

    years = _next_fy(ds["fy_labels"], 5)
    out = {"years": years, "scenarios": {}}

    for sc in SCENARIOS:
        if user_g and sc == "base":
            gpath = user_g
        else:
            base_path = user_g or [g1 + (long_run - g1) * (t / 5.0) for t in range(5)]
            if sc == "base":
                gpath = base_path
            elif sc == "bear":
                gpath = [max(-0.12, g * 0.55 - 0.02) for g in base_path]
            else:
                gpath = [min(0.6, g * 1.3 + 0.02) for g in base_path]
        if sc == "base":
            m_target = base_target
        elif sc == "bear":
            m_target = base_target - max(0.015, opm_sd)
        else:
            m_target = base_target + min(0.02, 0.5 * opm_sd + 0.01)
        mpath = [opm_latest + (m_target - opm_latest) * min(1.0, (t + 1) / 3.0) for t in range(5)]

        rows = {k: [] for k in ("sales", "sales_growth", "ebitda", "ebitda_margin", "depreciation", "ebit",
                                "ebit_margin", "interest", "other_income", "pbt", "tax", "pat", "pat_margin",
                                "shares", "eps", "eps_growth", "cfo", "capex", "fcf", "fcff", "equity",
                                "net_debt", "roce", "roe")}
        sales, eq, shares, net_debt = sales0, equity0, shares0, debt0 - cash0
        prev_eps = last_ok(A["eps"])
        for t in range(5):
            g = gpath[t]
            new_sales = sales * (1 + g)
            d_sales = new_sales - sales
            sales = new_sales
            if ds.get("is_financial"):
                pm = pat_margin_hist * (0.85 if sc == "bear" else 1.1 if sc == "bull" else 1.0)
                pat = sales * pm
                ebitda = ebit = da = interest = oi = pbt = taxv = None
                margin = None
                dwc = 0.0
                capex = 0.0
            else:
                margin = mpath[t]
                ebitda = sales * margin
                da = sales * da_pct
                ebit = ebitda - da
                interest = interest0
                oi = sales * oi_pct
                pbt = ebit - interest + oi
                taxv = max(0.0, pbt * tax)
                pat = pbt - taxv
                dwc = d_sales * wc_ratio
                capex = sales * capex_pct
            shares = shares * (1 + dilution) if ok(shares) else None
            eps = div(pat, shares)  # INR crore / crore shares, or USD mn / mn shares -> per-share
            cfo = (pat + (da or 0) - dwc) if not ds.get("is_financial") else None
            fcf = (cfo - capex) if ok(cfo) else None
            fcff = (ebit * (1 - tax) + da - capex - dwc) if ok(ebit) else None
            eq_prev = eq
            eq = eq + pat * (1 - payout)
            if ok(fcf):
                net_debt = net_debt - (fcf - pat * payout)
            rows["sales"].append(sales)
            rows["sales_growth"].append(g)
            rows["ebitda"].append(ebitda)
            rows["ebitda_margin"].append(margin)
            rows["depreciation"].append(da)
            rows["ebit"].append(ebit)
            rows["ebit_margin"].append(div(ebit, sales))
            rows["interest"].append(interest)
            rows["other_income"].append(oi)
            rows["pbt"].append(pbt)
            rows["tax"].append(taxv)
            rows["pat"].append(pat)
            rows["pat_margin"].append(div(pat, sales))
            rows["shares"].append(shares)
            rows["eps"].append(eps)
            rows["eps_growth"].append((eps / prev_eps - 1) if ok(eps) and ok(prev_eps) and prev_eps > 0 else None)
            prev_eps = eps
            rows["cfo"].append(cfo)
            rows["capex"].append(capex)
            rows["fcf"].append(fcf)
            rows["fcff"].append(fcff)
            rows["equity"].append(eq)
            rows["net_debt"].append(net_debt)
            cap_emp = eq + max(0.0, net_debt + cash0) if not ds.get("is_financial") else None
            rows["roce"].append(div(ebit, cap_emp) if ok(cap_emp) and cap_emp > 0 else None)
            rows["roe"].append(div(pat, (eq + eq_prev) / 2))
        base_sales = [sales0] + rows["sales"]
        base_pat = [last_ok(A["net_profit"])] + rows["pat"]
        base_eps = [last_ok(A["eps"])] + rows["eps"]
        base_ebitda = [last_ok(A["ebitda"])] + rows["ebitda"]
        out["scenarios"][sc] = {
            "rows": rows,
            "cagr_5y": {"sales": cagr(base_sales, 5), "ebitda": cagr(base_ebitda, 5) if all(ok(x) for x in base_ebitda) else None,
                        "pat": cagr(base_pat, 5), "eps": cagr(base_eps, 5)},
            "avg_ebitda_margin": mean(rows["ebitda_margin"]),
        }

    # prediction interval on base revenue from backtest error
    sigma = ens["sigma"]
    base_sales = out["scenarios"]["base"]["rows"]["sales"]
    import math

    out["base_interval_80"] = {
        "sales_low": [s * math.exp(-1.28 * sigma * math.sqrt(t + 1)) for t, s in enumerate(base_sales)],
        "sales_high": [s * math.exp(1.28 * sigma * math.sqrt(t + 1)) for t, s in enumerate(base_sales)],
    }
    out["ml"] = ens
    out["assumptions"] = assumptions
    out["history"] = {
        "years": ds["fy_labels"][-6:],
        "sales": A["sales"][-6:], "ebitda": A["ebitda"][-6:], "ebitda_margin": A["opm"][-6:],
        "pat": A["net_profit"][-6:], "eps": A["eps"][-6:],
    }
    out["external_estimates"] = {}
    tj = (ds.get("third_party") or {}).get("tijori") or {}
    if ok(tj.get("forward_eps_cagr")):
        out["external_estimates"]["tijori_forward_eps_cagr_5y"] = tj["forward_eps_cagr"]
        out["external_estimates"]["note"] = ("Derived from Tijori P/E and PEG (PEG = P/E / 5y forward EPS CAGR); "
                                             "third-party estimate, shown for comparison only")
    out["model_version"] = settings.MODEL_VERSION
    out["currency"], out["unit"] = ds["currency"], ds["unit"]
    out["data_basis"] = ds["basis"]
    return out

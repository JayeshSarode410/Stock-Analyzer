"""Financial analyst: deterministic diagnostics on normalized statements."""
from __future__ import annotations

from ..util import cagr, div, last_ok, mean, ok, pct, r, slope, stdev, vals, yoy


def diagnostics(ds: dict) -> dict:
    A = ds["annual"]
    q = ds["quarterly"]
    sales, ebitda, np_, eps = A["sales"], A["ebitda"], A["net_profit"], A["eps"]

    growth = {}
    for label, series in (("sales", sales), ("ebitda", ebitda), ("net_profit", np_), ("eps", eps)):
        growth[label] = {f"{y}y": cagr(series, y) for y in (3, 5, 10)}
    sales_yoy = yoy(sales)
    growth["sales_yoy"] = sales_yoy
    growth["years_of_sales_growth_last10"] = sum(1 for g in sales_yoy[-10:] if ok(g) and g > 0)
    growth["years_of_profit_growth_last10"] = sum(1 for g in yoy(np_)[-10:] if ok(g) and g > 0)

    # quarterly momentum: latest quarter vs same quarter last year
    qm = {}
    if len(q.get("sales", [])) >= 5:
        qm["sales_yoy_latest_q"] = div(q["sales"][-1], q["sales"][-5])
        qm["sales_yoy_latest_q"] = qm["sales_yoy_latest_q"] - 1 if ok(qm["sales_yoy_latest_q"]) else None
        npq = q.get("net_profit", [])
        if len(npq) >= 5 and ok(npq[-5]) and npq[-5] > 0 and ok(npq[-1]):
            qm["profit_yoy_latest_q"] = npq[-1] / npq[-5] - 1
        last4 = vals(q["sales"][-4:])
        prev4 = vals(q["sales"][-8:-4])
        if len(last4) == 4 and len(prev4) == 4:
            qm["sales_ttm_growth"] = sum(last4) / sum(prev4) - 1
    growth["quarterly"] = qm

    opm = A["opm"]
    margins = {
        "opm_latest": last_ok(opm),
        "opm_5y_avg": mean(opm[-5:]),
        "opm_10y_avg": mean(opm[-10:]),
        "opm_volatility": stdev(opm[-10:]),
        "opm_trend_per_year": slope(opm[-6:]),
        "net_margin_latest": div(last_ok(np_), last_ok(sales)),
        "ebit_margin_latest": div(last_ok(A["ebit"]), last_ok(sales)),
    }

    returns = {
        "roce_latest": last_ok(A["roce"]),
        "roce_5y_avg": mean(A["roce"][-5:]),
        "roce_min_5y": min(vals(A["roce"][-5:])) if vals(A["roce"][-5:]) else None,
        "roe_latest": last_ok(A["roe"]),
        "roe_5y_avg": mean(A["roe"][-5:]),
    }

    cfo5 = vals(A["cfo"][-5:])
    ebitda5 = vals(ebitda[-5:])
    np5 = vals(np_[-5:])
    cash = {
        "cfo_to_ebitda_5y": (sum(cfo5) / sum(ebitda5)) if cfo5 and ebitda5 and sum(ebitda5) > 0 else None,
        "cfo_to_pat_5y": (sum(cfo5) / sum(np5)) if cfo5 and np5 and sum(np5) > 0 else None,
        "fcf_5y_sum": sum(vals(A["fcf"][-5:])) if vals(A["fcf"][-5:]) else None,
        "fcf_positive_years_5y": sum(1 for x in A["fcf"][-5:] if ok(x) and x > 0),
        "capex_to_sales_5y": div(sum(vals(A["capex"][-5:])), sum(vals(sales[-5:]))) if vals(A["capex"][-5:]) else None,
        "capex_to_depreciation_5y": div(sum(vals(A["capex"][-5:])), sum(vals(A["depreciation"][-5:]))),
    }

    eq, debt = last_ok(A["equity"]), last_ok(A["borrowings"]) or 0.0
    cashinv = last_ok(A.get("cash_investments", [])) or 0.0
    ebit_l, int_l = last_ok(A["ebit"]), last_ok(A["interest"])
    balance = {
        "debt_to_equity": div(debt, eq) if ok(eq) and eq > 0 else None,
        "net_debt": debt - cashinv,
        "net_debt_to_ebitda": div(debt - cashinv, last_ok(ebitda)),
        "interest_coverage": div(ebit_l, int_l) if ok(int_l) and int_l > 0 else (99.0 if ok(ebit_l) and ebit_l > 0 else None),
        "cwip_to_fixed_assets": div(last_ok(A["cwip"]), last_ok(A["fixed_assets"])),
        "debt_trend_5y": cagr([x if ok(x) and x > 0 else None for x in A["borrowings"]], 5),
    }

    wc = {
        "receivable_days_latest": last_ok(A["receivable_days"]),
        "receivable_days_trend": slope(A["receivable_days"][-6:]),
        "inventory_days_latest": last_ok(A["inventory_days"]),
        "inventory_days_trend": slope(A["inventory_days"][-6:]),
        "wc_days_latest": last_ok(A["wc_days"]),
        "wc_days_trend": slope(A["wc_days"][-6:]),
    }

    # accounting quality signals
    flags = []
    rec_growth = None
    if ok(wc["receivable_days_trend"]) and wc["receivable_days_trend"] > 5:
        flags.append("Receivable days rising faster than sales (possible aggressive revenue recognition)")
    if ok(cash["cfo_to_ebitda_5y"]) and cash["cfo_to_ebitda_5y"] < 0.6:
        flags.append(f"Weak cash conversion: 5y CFO/EBITDA {cash['cfo_to_ebitda_5y']:.0%}")
    oi, pbt = last_ok(A["other_income"]), last_ok(A["pbt"])
    if ok(oi) and ok(pbt) and pbt > 0 and oi / pbt > 0.25 and not ds.get("is_financial"):
        flags.append(f"Other income is {oi / pbt:.0%} of PBT - core earnings lower than headline")
    sh = vals(A.get("shares", []))
    dilution = cagr(sh, min(5, len(sh) - 1)) if len(sh) > 2 else None
    if ok(dilution) and dilution > 0.03:
        flags.append(f"Share count growing {dilution:.1%}/yr (equity dilution)")
    tr = vals(A["tax_rate"][-3:])
    if tr and mean(tr) < 0.15 and ds["country"] == "IN":
        flags.append(f"Low average tax rate {mean(tr):.0%} - check for one-offs or tax holidays")

    return {
        "growth": growth,
        "margins": margins,
        "returns": returns,
        "cash": cash,
        "balance": balance,
        "working_capital": wc,
        "dilution_cagr": dilution,
        "accounting_flags": flags,
        "receivable_growth": rec_growth,
        "summary": _summary(ds, growth, margins, returns, cash, balance),
    }


def _summary(ds, growth, margins, returns, cash, balance) -> str:
    unit = f"{ds['currency']} {ds['unit']}"
    parts = []
    g5 = growth["sales"]["5y"]
    if ok(g5):
        parts.append(f"Sales grew {pct(g5)}% a year over 5 years")
    p5 = growth["net_profit"]["5y"]
    if ok(p5):
        parts.append(f"profit {pct(p5)}% a year")
    if ok(margins["opm_latest"]):
        parts.append(f"operating margin {pct(margins['opm_latest'])}% (5y avg {pct(margins['opm_5y_avg'])}%)")
    if ok(returns["roce_5y_avg"]):
        parts.append(f"5y average ROCE {pct(returns['roce_5y_avg'])}%")
    if ok(cash["cfo_to_ebitda_5y"]):
        parts.append(f"{pct(cash['cfo_to_ebitda_5y'], 0)}% of EBITDA converted to operating cash")
    if ok(balance["debt_to_equity"]):
        parts.append(f"debt/equity {r(balance['debt_to_equity'])}")
    return "; ".join(parts) + f". Figures in {unit}, {ds['basis']} basis ({ds['accounting']})."

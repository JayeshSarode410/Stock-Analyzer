"""Relative valuation: P/E, forward P/E, PEG, EV/EBITDA, P/B, yields."""
from __future__ import annotations

from ..util import div, last_ok, ok


def multiples(ds: dict, fc: dict, coc: dict) -> dict:
    m = ds["market"]
    A = ds["annual"]
    price, mcap = m.get("price"), m.get("market_cap")
    ttm = ds.get("ttm") or {}
    eps_ttm = ttm.get("eps") or last_ok(A["eps"])
    base = fc["scenarios"]["base"]
    eps_fwd = base["rows"]["eps"][0]
    eps_cagr = base["cagr_5y"]["eps"]
    debt = last_ok(A["borrowings"]) or 0.0
    cash = last_ok(A.get("cash_investments", [])) or 0.0
    ev = (mcap + debt - cash) if ok(mcap) else None
    ebitda = ttm.get("ebitda") or last_ok(A["ebitda"])
    pe = div(price, eps_ttm) if ok(eps_ttm) and eps_ttm > 0 else None
    fpe = div(price, eps_fwd) if ok(eps_fwd) and eps_fwd > 0 else None
    peg = div(pe, eps_cagr * 100) if ok(pe) and ok(eps_cagr) and eps_cagr > 0 else None
    dy = m.get("dividend_yield")
    # Lynch: (EPS growth % + dividend yield %) / PE ; >=2 attractive, <1 poor
    lynch_ratio = div(((eps_cagr or 0) * 100 + (dy or 0) * 100), pe) if ok(pe) else None
    # PEG = 1 fair value on forward EPS (capped growth 25 for sanity)
    peg1_value = eps_fwd * min(max((eps_cagr or 0) * 100, 5), 25) if ok(eps_fwd) else None
    tj = (ds.get("third_party") or {}).get("tijori") or {}
    return {
        "pe_ttm": pe,
        "pe_forward": fpe,
        "peg": peg,
        "peg_third_party": tj.get("peg"),
        "lynch_ratio": lynch_ratio,
        "ev": ev,
        "ev_ebitda": div(ev, ebitda) if ok(ev) and ok(ebitda) and ebitda > 0 else None,
        "price_to_book": m.get("pb"),
        "price_to_sales": div(mcap, ttm.get("sales") or last_ok(A["sales"])) if ok(mcap) else None,
        "earnings_yield": div(1, pe) if ok(pe) else None,
        "fcf_yield": div(last_ok(A["fcf"]), mcap) if ok(mcap) else None,
        "dividend_yield": dy,
        "risk_free": coc["risk_free"],
        "peg1_fair_value": peg1_value,
        "eps_ttm": eps_ttm,
        "eps_forward": eps_fwd,
        "eps_cagr_5y_base": eps_cagr,
    }

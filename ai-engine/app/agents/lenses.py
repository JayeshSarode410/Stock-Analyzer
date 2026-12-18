"""Investment-philosophy lenses.

These are analytical frameworks inspired by each investor's published approach - not endorsements
and not claims about what the investor would conclude. Every criterion is explicit and testable;
thresholds live in LENS_CONFIG so they can be tuned and versioned.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from ..util import div, mean, ok, pct, scale, wavg

LENS_CONFIG = {
    "lynch": {"fast_grower": 0.20, "slow_grower": 0.08, "peg_good": 1.0, "peg_bad": 2.0, "de_good": 0.35},
    "basant": {"profit_growth_good": 0.25, "sales_growth_good": 0.20, "roe_good": 0.20, "peg_ok": 1.5,
               "large_cap_inr_cr": 100000, "large_cap_usd_mn": 100000},
    "damodaran": {},
    "fisher": {},
}

TAILWIND_TERMS = ["consumption", "premium", "financial services", "insurance", "asset management", "capital market",
                  "electronics", "ems", "defence", "railway", "renewable", "solar", "ev ", "electric vehicle",
                  "data centre", "data center", "ai ", "artificial intelligence", "cloud", "digital", "healthcare",
                  "hospital", "diagnostic", "specialty chemical", "speciality chemical", "fmeg", "wires", "cables",
                  "power transmission", "infrastructure", "housing finance", "tourism", "hotel", "quick commerce",
                  "semiconductor", "pharma", "cdmo", "crdmo"]
CYCLICAL_TERMS = ["cement", "steel", "metal", "mining", "sugar", "commodity", "chemical", "real estate", "shipping",
                  "airline", "oil", "refin", "paper", "tyre", "auto"]


def _c(name, value, score, weight, evidence, kind="documented_fact"):
    return {"criterion": name, "value": value, "score": None if score is None else round(score, 1), "weight": weight,
            "evidence": evidence, "evidence_type": kind}


def _contract(ds, agent, title, criteria, conclusion, extra=None, limitations=None, assumptions=None, risks=None):
    score = wavg((c["score"], c["weight"]) for c in criteria)
    scored = [c for c in criteria if c["score"] is not None]
    coverage = sum(c["weight"] for c in scored) / max(1, sum(c["weight"] for c in criteria))
    conf = "high" if coverage > 0.85 and ds.get("quality", {}).get("completeness", 0) > 0.9 else "medium" if coverage > 0.6 else "low"
    out = {
        "company_id": ds["company_id"],
        "agent": agent,
        "title": title,
        "as_of": datetime.now(timezone.utc).date().isoformat(),
        "score": round(score, 1) if ok(score) else None,
        "verdict": _verdict(score),
        "conclusion": conclusion,
        "criteria": criteria,
        "facts": [{"claim": c["evidence"], "criterion": c["criterion"], "evidence_type": c["evidence_type"]}
                  for c in scored if c["evidence"]],
        "assumptions": assumptions or [],
        "risks": risks or [],
        "confidence": conf,
        "limitations": limitations or [],
    }
    out.update(extra or {})
    return out


def _verdict(s):
    if not ok(s):
        return "insufficient data"
    return "strong fit" if s >= 70 else "partial fit" if s >= 50 else "weak fit"


# ------------------------------------------------------------------------------------------- Lynch

def lynch(ds, diag, fc, val, rel, bq) -> dict:
    cfg = LENS_CONFIG["lynch"]
    g = diag["growth"]
    eps5 = g["eps"]["5y"] or g["net_profit"]["5y"]
    sales5 = g["sales"]["5y"]
    fwd = fc["scenarios"]["base"]["cagr_5y"]["eps"]
    text = f"{ds.get('sector') or ''} {ds.get('industry') or ''}".lower()
    np_ = ds["annual"]["net_profit"]
    mcap = ds["market"].get("market_cap")
    cash = (ds["annual"].get("cash_investments") or [None])[-1]

    # category
    if any(t in text for t in CYCLICAL_TERMS):
        cat = "Cyclical"
    elif len(np_) >= 3 and ok(np_[-3]) and ok(np_[-1]) and np_[-3] <= 0 < np_[-1]:
        cat = "Turnaround"
    elif ok(rel.get("price_to_book")) and rel["price_to_book"] < 1.0:
        cat = "Asset play"
    elif ok(eps5) and eps5 >= cfg["fast_grower"]:
        cat = "Fast grower"
    elif ok(eps5) and eps5 < cfg["slow_grower"]:
        cat = "Slow grower"
    else:
        cat = "Stalwart"

    C = []
    peg = rel.get("peg")
    C.append(_c("PEG ratio (P/E ÷ EPS growth)", round(peg, 2) if ok(peg) else None, scale(peg, cfg["peg_bad"] + 0.5, cfg["peg_good"] - 0.3),
                25 if cat in ("Fast grower", "Stalwart") else 15,
                f"P/E {rel['pe_ttm']:.1f} vs base-case EPS CAGR {pct(rel['eps_cagr_5y_base'])}%" if ok(rel.get("pe_ttm")) else "P/E unavailable",
                "model_inference"))
    lr = rel.get("lynch_ratio")
    C.append(_c("(EPS growth + dividend yield) ÷ P/E", round(lr, 2) if ok(lr) else None, scale(lr, 0.5, 2.0), 10,
                "Lynch: ≥2 attractive, <1 poor", "model_inference"))
    yrs = g["years_of_profit_growth_last10"]
    n = len([x for x in g["sales_yoy"][-10:] if ok(x)])
    C.append(_c("Earnings consistency", f"{yrs}/{n} years of profit growth", scale(yrs / n if n else None, 0.4, 0.9), 15,
                "profit grew in most years" if n and yrs / n >= 0.7 else "uneven earnings record"))
    C.append(_c("Earnings growth rate (5y EPS CAGR)", pct(eps5), scale(eps5, 0.0, 0.25), 15 if cat == "Fast grower" else 10,
                f"5y EPS/profit CAGR {pct(eps5)}%; base forecast {pct(fwd)}%"))
    de = diag["balance"]["debt_to_equity"]
    C.append(_c("Low debt", round(de, 2) if ok(de) else None, scale(de, 1.0, cfg["de_good"] / 2) if not ds.get("is_financial") else None, 10,
                f"debt/equity {de:.2f}" if ok(de) else "n/a (financial company)"))
    inv_t, s_yoy = diag["working_capital"]["inventory_days_trend"], g["sales_yoy"]
    C.append(_c("Inventories not outrunning sales", round(inv_t, 1) if ok(inv_t) else None, scale(inv_t, 8, -2), 5,
                f"inventory-days trend {inv_t:+.1f}/yr" if ok(inv_t) else "no inventory data"))
    sh = ds.get("shareholding") or {}
    inst = [(f or 0) + (d or 0) for f, d in zip(sh.get("fiis", []), sh.get("diis", [])) if ok(f) or ok(d)]
    if inst:
        C.append(_c("Under-owned by institutions", f"{inst[-1]:.1f}%", scale(inst[-1], 45, 10), 5,
                    f"FII+DII ownership {inst[-1]:.1f}% (lower = less discovered)"))
    prom = [x for x in sh.get("promoters", []) if ok(x)]
    if len(prom) >= 5:
        ch = prom[-1] - prom[-5]
        C.append(_c("Insiders buying", f"{ch:+.2f} pts", scale(ch, -2, 1), 5, f"promoter stake change over ~4 quarters {ch:+.2f} pts"))
    if ok(cash) and ok(mcap) and mcap > 0:
        C.append(_c("Cash cushion", f"{pct(cash / mcap, 1)}% of market cap", scale(cash / mcap, 0.0, 0.25), 5,
                    "net cash/investments relative to market value"))
    C.append(_c("Business is understandable", None, None, 5,
                "Qualitative - read the business description; not scored automatically", "model_inference"))
    conclusion = (f"Lynch category: {cat}. " +
                  (f"PEG {peg:.2f} " + ("looks reasonable" if peg <= 1.2 else "is demanding" if peg >= 2 else "is fair") + " for the growth on offer. " if ok(peg) else "") +
                  f"Earnings rose in {yrs} of the last {n} years.")
    return _contract(ds, "lynch", "Peter Lynch lens - growth at a reasonable price", C, conclusion,
                     extra={"category": cat},
                     limitations=["'Understandable business' and 'story' checks need human judgement.",
                                  "PEG uses the model's base-case EPS growth; verify against management guidance."])


# ------------------------------------------------------------------------------------------- Basant Maheshwari

def basant(ds, diag, fc, val, rel, bq, mq) -> dict:
    cfg = LENS_CONFIG["basant"]
    g = diag["growth"]
    p3, p5 = g["net_profit"]["3y"], g["net_profit"]["5y"]
    s3, s5 = g["sales"]["3y"], g["sales"]["5y"]
    fwd_pat = fc["scenarios"]["base"]["cagr_5y"]["pat"]
    C = []
    pg = mean([p3, p5]) if ok(p3) or ok(p5) else None
    C.append(_c("Earnings growth ≥ 20-25%", pct(pg), scale(pg, 0.05, cfg["profit_growth_good"]), 25,
                f"3y profit CAGR {pct(p3)}%, 5y {pct(p5)}%; base forecast {pct(fwd_pat)}%"))
    sg = mean([s3, s5]) if ok(s3) or ok(s5) else None
    C.append(_c("Revenue scalability", pct(sg), scale(sg, 0.05, cfg["sales_growth_good"]), 15,
                f"3y sales CAGR {pct(s3)}%, 5y {pct(s5)}%"))
    qm = g["quarterly"].get("profit_yoy_latest_q")
    C.append(_c("Current earnings momentum (latest quarter YoY)", pct(qm), scale(qm, -0.05, 0.3), 10,
                f"latest quarter profit {pct(qm)}% YoY" if ok(qm) else "quarterly data unavailable"))
    mt = diag["margins"]["opm_trend_per_year"]
    C.append(_c("Operating leverage (margin trend)", f"{mt * 100:+.2f} pts/yr" if ok(mt) else None, scale(mt, -0.01, 0.01), 10,
                "margins expanding as the business scales" if ok(mt) and mt > 0 else "margins flat/declining"))
    roe = diag["returns"]["roe_5y_avg"]
    C.append(_c("High return on equity", pct(roe), scale(roe, 0.10, cfg["roe_good"] + 0.05), 10, f"5y avg ROE {pct(roe)}%"))
    peg = rel.get("peg")
    C.append(_c("Growth at a sensible price (P/E vs growth)", round(peg, 2) if ok(peg) else None,
                scale(peg, 3.0, 0.8), 10, "Maheshwari accepts higher P/Es for durable high growth; penalises PEG well above 1.5",
                "model_inference"))
    mcap = ds["market"].get("market_cap")
    big = cfg["large_cap_inr_cr"] if ds["country"] == "IN" else cfg["large_cap_usd_mn"]
    if ok(mcap):
        C.append(_c("Runway: size vs opportunity", f"mcap {mcap:,.0f} {ds['currency']} {ds['unit']}", scale(mcap, big * 3, big / 10), 5,
                    "smaller, emerging leaders have more room to compound"))
    blob = f"{ds.get('sector') or ''} {ds.get('industry') or ''} {ds.get('about') or ''} {' '.join(((ds.get('third_party') or {}).get('tijori') or {}).get('snapshot', []))}".lower()
    tail = sorted({t.strip() for t in TAILWIND_TERMS if t in blob})
    cyc = any(t in blob[:200] for t in CYCLICAL_TERMS)
    C.append(_c("Sector tailwind", ", ".join(tail) or "none detected", (min(95, 55 + 10 * len(tail)) if tail else 35) - (20 if cyc else 0), 10,
                ("structural themes: " + ", ".join(tail)) if tail else "no structural growth theme detected in descriptions", "third_party"))
    de = diag["balance"]["debt_to_equity"]
    C.append(_c("Low leverage", round(de, 2) if ok(de) else None, scale(de, 1.0, 0.1) if not ds.get("is_financial") else None, 5,
                f"debt/equity {de:.2f}" if ok(de) else "n/a"))
    C.append(_c("Management quality", mq.get("rating"), mq.get("score"), 10, "from management-quality assessment", "model_inference"))
    gov = (ds.get("shareholding") or {}).get("government", [])
    psu = ok(gov[-1]) and gov[-1] > 50 if gov else False
    lim = ["Maheshwari's process relies heavily on reading management commentary and industry structure; scores are proxies."]
    if psu:
        lim.append("Government-controlled company - this framework is generally cautious on PSUs.")
    conclusion = (f"Profit compounding {pct(pg)}% a year with sales {pct(sg)}%; " +
                  ("fits the high-growth, scalable profile. " if ok(pg) and pg >= 0.2 else "growth is below the 20%+ this framework looks for. ") +
                  (f"Tailwinds: {', '.join(tail[:4])}." if tail else ""))
    return _contract(ds, "basant", "Basant Maheshwari lens - scalable earnings growth", C, conclusion, limitations=lim)


# ------------------------------------------------------------------------------------------- Damodaran

def damodaran(ds, diag, fc, val, rel) -> dict:
    C = []
    mos = val.get("margin_of_safety")
    C.append(_c("Intrinsic value vs price", f"{pct(mos, 0)}%" if ok(mos) else None, scale(mos, -0.4, 0.4), 30,
                f"base value {val['intrinsic_value_per_share']:.2f} vs price {val['price']:.2f} {ds['per_share_unit']}"
                if ok(mos) else "price or value unavailable", "model_inference"))
    mc = val.get("monte_carlo") or {}
    pab = mc.get("prob_above_price")
    C.append(_c("Probability value exceeds price (Monte Carlo)", f"{pct(pab, 0)}%" if ok(pab) else None, scale(pab, 0.2, 0.8), 15,
                f"{mc.get('runs')} simulations varying growth, margin, WACC, terminal growth" if ok(pab) else "not run", "model_inference"))
    rd = val.get("reverse_dcf") or {}
    imp, base_g = rd.get("implied_growth_5y"), fc["scenarios"]["base"]["cagr_5y"]["sales"]
    hist = diag["growth"]["sales"]["5y"]
    if ok(imp) and ok(base_g):
        C.append(_c("Expectations embedded in price (reverse DCF)", f"{pct(imp)}% implied", scale(imp - base_g, 0.08, -0.04), 15,
                    f"market implies {pct(imp)}% revenue growth vs model base {pct(base_g)}% and 5y history {pct(hist)}%",
                    "model_inference"))
    coc = val["cost_of_capital"]
    roce = diag["returns"]["roce_5y_avg"] if not ds.get("is_financial") else diag["returns"]["roe_5y_avg"]
    hurdle = coc["wacc"] if not ds.get("is_financial") else coc["cost_of_equity"]
    if ok(roce):
        C.append(_c("Value creation: return on capital vs cost of capital", f"{pct(roce - hurdle)} pts", scale(roce - hurdle, -0.03, 0.15), 15,
                    f"{'ROCE' if not ds.get('is_financial') else 'ROE'} {pct(roce)}% vs {'WACC' if not ds.get('is_financial') else 'cost of equity'} {pct(hurdle)}%"))
    ts = (val.get("scenarios", {}).get("base") or {}).get("terminal_share")
    if ok(ts):
        C.append(_c("Reliance on terminal value", f"{pct(ts, 0)}%", scale(ts, 0.9, 0.5), 10,
                    "lower share = more of the value visible in the next decade", "model_inference"))
    bear, bull = (val.get("scenarios", {}).get("bear") or {}).get("per_share"), (val.get("scenarios", {}).get("bull") or {}).get("per_share")
    if ok(bear) and ok(bull) and ok(val.get("intrinsic_value_per_share")) and val["intrinsic_value_per_share"] > 0:
        width = (bull - bear) / val["intrinsic_value_per_share"]
        C.append(_c("Valuation uncertainty (bull-bear range)", f"{pct(width, 0)}% of base", scale(width, 1.5, 0.4), 5,
                    f"bear {bear:.0f} – bull {bull:.0f}", "model_inference"))
    ey, rf = rel.get("earnings_yield"), coc["risk_free"]
    if ok(ey):
        C.append(_c("Earnings yield vs risk-free rate", f"{pct(ey)}% vs {pct(rf)}%", scale(ey - rf, -0.05, 0.03), 10,
                    "relative pricing check", "model_inference"))
    assumptions = [{"name": k, "value": round(v, 4) if isinstance(v, float) else v} for k, v in coc.items()]
    if val.get("inputs"):
        assumptions += [{"name": k, "value": round(v, 4) if isinstance(v, float) else v}
                        for k, v in val["inputs"].items() if k in ("sales_to_capital", "terminal_growth", "terminal_roic")]
    vps = val.get("intrinsic_value_per_share")
    conclusion = (f"Base-case value {vps:,.2f} {ds['per_share_unit']}/share (bear {bear:,.0f}, bull {bull:,.0f}) "
                  if ok(vps) and ok(bear) and ok(bull) else "") + \
                 (f"vs price {val['price']:,.2f}: margin of safety {pct(mos, 0)}%. " if ok(mos) else "") + \
                 (rd.get("interpretation") or "")
    return _contract(ds, "damodaran", "Aswath Damodaran lens - intrinsic value, narrative to numbers", C, conclusion,
                     assumptions=assumptions,
                     limitations=["Cost of capital uses industry-average betas and a country risk premium; override if you disagree.",
                                  "Sales-to-capital reinvestment is a simplification of capex + working capital."] + val.get("warnings", []))


# ------------------------------------------------------------------------------------------- Fisher

def fisher(ds, diag, fc, sent, bq, mq) -> dict:
    g = diag["growth"]
    A = ds["annual"]
    C = []
    s5, base = g["sales"]["5y"], fc["scenarios"]["base"]["cagr_5y"]["sales"]
    C.append(_c("1. Products/services with years of sales growth ahead", f"{pct(s5)}% hist / {pct(base)}% base",
                scale(mean([s5, base]), 0.03, 0.18), 15, f"5y sales CAGR {pct(s5)}%; base forecast {pct(base)}%"))
    rnd = [div(r, s) for r, s in zip(A.get("rnd", []), A["sales"]) if ok(r)]
    cw = diag["balance"]["cwip_to_fixed_assets"]
    capex_dep = diag["cash"]["capex_to_depreciation_5y"]
    if rnd:
        C.append(_c("2-3. Commitment to & effectiveness of R&D", f"R&D {pct(rnd[-1])}% of sales", scale(rnd[-1], 0.0, 0.10), 10,
                    f"R&D intensity {pct(rnd[-1])}% with sales growth {pct(s5)}%"))
    else:
        C.append(_c("2-3. Reinvestment in new capacity/products (proxy)", f"capex {capex_dep:.1f}x depreciation" if ok(capex_dep) else None,
                    scale(capex_dep, 0.8, 2.0), 10, "R&D not disclosed separately; capex vs depreciation used as a reinvestment proxy",
                    "model_inference"))
    rd = diag["working_capital"]["receivable_days_latest"]
    C.append(_c("4. Sales organisation / pricing power (proxy: receivable days)", f"{rd:.0f} days" if ok(rd) else None,
                scale(rd, 120, 20), 5, "short collection cycles suggest bargaining power", "model_inference"))
    opm = diag["margins"]["opm_5y_avg"]
    C.append(_c("5. Worthwhile profit margins", f"{pct(opm)}%", scale(opm, 0.06, 0.25) if not ds.get("is_financial") else None, 10,
                f"5y avg EBITDA margin {pct(opm)}%"))
    mt = diag["margins"]["opm_trend_per_year"]
    C.append(_c("6. Maintaining/improving margins", f"{mt * 100:+.2f} pts/yr" if ok(mt) else None, scale(mt, -0.01, 0.008), 10,
                "trend of EBITDA margin over last 6 years"))
    strikes = [i for i in sent.get("items", []) if re.search(r"\b(strike|lockout|labour unrest|layoff)", (i.get("title") or "").lower())]
    C.append(_c("7. Labour and personnel relations", f"{len(strikes)} adverse events", 80 if not strikes else 30, 5,
                "no strikes/lockouts in reviewed news & filings" if not strikes else strikes[0]["title"], "documented_fact"))
    mc = sum(1 for i in sent.get("items", []) if i.get("event_type") == "management_change")
    C.append(_c("8-9. Executive relations & depth of management", f"{mc} management-change disclosures", max(25, 85 - 15 * mc), 10,
                "frequent senior exits can signal weak bench strength", "documented_fact"))
    c2p = diag["cash"]["cfo_to_pat_5y"]
    flags = diag.get("accounting_flags", [])
    C.append(_c("10. Cost & accounting controls", f"CFO/PAT {pct(c2p, 0)}%", (scale(c2p, 0.5, 1.1) or 50) - 10 * len(flags), 10,
                "; ".join(flags) or "cash flows back reported profits"))
    roce = diag["returns"]["roce_5y_avg"]
    C.append(_c("11. Industry-specific competitive edge (ROCE proxy)", f"{pct(roce)}%", scale(roce, 0.10, 0.30), 10,
                "sustained high ROCE implies a competitive advantage"))
    payout = mean(A["payout"][-5:])
    C.append(_c("12. Long-range outlook (reinvestment vs payout)", f"payout {pct(payout)}%", scale(abs((payout or 0.3) - 0.3), 0.5, 0.0), 5,
                "balance between reinvesting for growth and rewarding shareholders", "model_inference"))
    dil = diag.get("dilution_cagr")
    C.append(_c("13. No excessive equity dilution", f"{pct(dil)}%/yr" if ok(dil) else None, scale(dil, 0.05, 0.0), 5,
                f"share count CAGR {pct(dil)}%"))
    C.append(_c("14. Management candour in bad times", None, None, 5,
                "Requires reading earnings-call transcripts across a downturn (use Research chat on uploaded transcripts)"))
    gflags = mq.get("governance_flags", [])
    C.append(_c("15. Integrity", f"{len(gflags)} governance flags", max(10, 95 - 30 * len(gflags)), 10,
                "; ".join(f["title"][:80] for f in gflags[:2]) or "no integrity red flags found in reviewed disclosures"))
    conclusion = (f"Durability: business quality '{bq.get('rating')}', management '{mq.get('rating')}'. "
                  f"Sales runway {pct(base)}%/yr base case with margins {('improving' if ok(mt) and mt > 0 else 'stable/declining')}.")
    return _contract(ds, "fisher", "Philip Fisher lens - 15 points & scuttlebutt", C, conclusion,
                     limitations=["Several of Fisher's points (sales organisation, depth of management, candour) are qualitative; "
                                  "scores here are proxies and should be validated by scuttlebutt - talking to customers, "
                                  "suppliers, competitors and ex-employees."])

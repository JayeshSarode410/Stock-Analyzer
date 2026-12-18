"""Risk analyst: prioritised risk register + opportunity/catalyst list + hard-warning gates."""
from __future__ import annotations

import re

from ..util import ok, pct

SEV = {"high": 3, "medium": 2, "low": 1}
CYCLICAL = ["cement", "steel", "metal", "mining", "chemical", "sugar", "auto", "real estate", "construction",
            "shipping", "airline", "oil", "refin", "paper", "textile", "commodit"]
FX_EXPOSED = ["software", "it services", "pharma", "export", "textile", "chemicals"]
CONCENTRATION = [r"top (?:\d+|five|ten) customers", r"single customer", r"customer concentration",
                 r"largest customer", r"dependence on"]


def _risk(cls, risk, severity, likelihood, evidence, trigger, source):
    return {"class": cls, "risk": risk, "severity": severity, "likelihood": likelihood,
            "evidence": evidence, "monitoring_trigger": trigger, "source": source}


def build(ds: dict, diag: dict, fc: dict, val: dict, rel: dict, sent: dict, mgmt: dict) -> dict:
    R, O, hard = [], [], []
    A = ds["annual"]
    bal, cash, mg, wc, g = diag["balance"], diag["cash"], diag["margins"], diag["working_capital"], diag["growth"]
    fin = ds.get("is_financial")
    text = f"{ds.get('sector') or ''} {ds.get('industry') or ''} {ds.get('about') or ''}".lower()
    tj = (ds.get("third_party") or {}).get("tijori") or {}

    # ---------------- balance sheet
    de = bal["debt_to_equity"]
    if not fin and ok(de) and de > 1.0:
        R.append(_risk("Balance sheet", "High leverage", "high" if de > 2 else "medium", "medium",
                       f"debt/equity {de:.2f}", "debt/equity above 1.5 or rising for 2 consecutive years", "statements"))
        if de > 2.5:
            hard.append(f"Leverage: debt/equity {de:.2f}")
    ic = bal["interest_coverage"]
    if not fin and ok(ic) and ic < 3:
        R.append(_risk("Balance sheet", "Thin interest coverage", "high" if ic < 1.5 else "medium", "medium",
                       f"EBIT covers interest {ic:.1f}x", "coverage below 2x", "statements"))
    nde = bal["net_debt_to_ebitda"]
    if not fin and ok(nde) and nde > 3:
        R.append(_risk("Balance sheet", "Net debt high relative to EBITDA", "medium", "medium",
                       f"net debt/EBITDA {nde:.1f}x", "net debt/EBITDA above 3.5x", "statements"))
    for f in tj.get("forensics", []):
        if f["check"] == "Contingent Liabilities" and f["status"] == "negative":
            R.append(_risk("Balance sheet", "Significant contingent liabilities", "medium", "low", f["detail"],
                           "new disclosures of claims/guarantees", "Tijori forensics"))

    # ---------------- cash flow
    c2e = cash["cfo_to_ebitda_5y"]
    if not fin and ok(c2e) and c2e < 0.6:
        R.append(_risk("Cash flow", "Weak cash conversion", "high" if c2e < 0.4 else "medium", "high",
                       f"5y CFO/EBITDA {pct(c2e, 0)}%", "CFO/EBITDA below 50% again this year", "cash flow statement"))
    if not fin and cash["fcf_positive_years_5y"] <= 2 and len([x for x in A["fcf"][-5:] if ok(x)]) >= 4:
        R.append(_risk("Cash flow", "Persistently negative free cash flow", "medium", "high",
                       f"FCF positive in only {cash['fcf_positive_years_5y']} of 5 years",
                       "funding gap met by debt or equity raises", "cash flow statement"))
    cfo5 = [x for x in A["cfo"][-5:] if ok(x)]
    if not fin and len(cfo5) >= 4 and sum(cfo5) < 0:
        hard.append("Cumulative 5-year operating cash flow is negative")
    if ok(wc["receivable_days_trend"]) and wc["receivable_days_trend"] > 5:
        R.append(_risk("Cash flow", "Receivables stretching", "medium", "medium",
                       f"receivable days rising {wc['receivable_days_trend']:+.1f}/yr (now {wc['receivable_days_latest']:.0f})",
                       "receivable days up again next quarter", "ratios"))
    if ok(wc["inventory_days_trend"]) and wc["inventory_days_trend"] > 5:
        R.append(_risk("Cash flow", "Inventory build-up", "medium", "medium",
                       f"inventory days rising {wc['inventory_days_trend']:+.1f}/yr", "inventory growing faster than sales", "ratios"))
    for flag in diag.get("accounting_flags", []):
        if "Other income" in flag or "tax" in flag:
            R.append(_risk("Cash flow", "Earnings quality", "low", "medium", flag, "share of non-core income rising", "statements"))

    # ---------------- governance
    for gf in mgmt.get("governance_flags", [])[:5]:
        sev = "high" if any(t in gf["term"] for t in ("auditor", "fraud", "sebi", "forensic", "default", "insolvency")) else "medium"
        R.append(_risk("Governance", f"Disclosure mentions '{gf['term']}'", sev, "medium",
                       f"{gf['date']}: {gf['title']}", "follow-up disclosures / regulator action", "exchange filing / news"))
        if sev == "high" and gf.get("source") != "news":
            # only the company's own filings can exclude it outright; press reports lower the score and are listed
            hard.append(f"Governance: {gf['term']} ({gf['date']})")
    for c in mgmt.get("criteria", []):
        if c["criterion"].startswith("Promoter holding change") and ok(c["score"]) and c["score"] < 30:
            R.append(_risk("Governance", "Promoters reducing stake", "medium", "medium", c["evidence"],
                           "further promoter selling in next shareholding filing", "shareholding pattern"))
        if c["criterion"] == "Pledge check" and c["value"] == "negative":
            R.append(_risk("Governance", "Promoter share pledging", "high", "medium", c["evidence"],
                           "pledge % rises or invocation", "Tijori forensics"))
            hard.append("Governance: significant promoter pledge")
    if ok(diag.get("dilution_cagr")) and diag["dilution_cagr"] > 0.03:
        R.append(_risk("Governance", "Equity dilution", "medium", "high", f"share count +{pct(diag['dilution_cagr'])}%/yr",
                       "new QIP / preferential / ESOP grants", "statements"))

    # ---------------- business
    if any(k in text for k in CYCLICAL):
        R.append(_risk("Business", "Cyclical industry", "medium", "high",
                       f"sector: {ds.get('sector') or ds.get('industry')}", "industry price/volume indicators turning", "sector classification"))
    if ok(mg["opm_volatility"]) and mg["opm_volatility"] > 0.04:
        R.append(_risk("Business", "Volatile margins / limited pricing power", "medium", "medium",
                       f"EBITDA margin std-dev {pct(mg['opm_volatility'])} pts over 10 years", "margin falls >200 bp YoY", "statements"))
    if ok(mg["opm_trend_per_year"]) and mg["opm_trend_per_year"] < -0.007:
        R.append(_risk("Business", "Margin erosion trend", "medium", "high",
                       f"EBITDA margin trending {mg['opm_trend_per_year'] * 100:+.1f} pts/yr", "another year of margin decline", "statements"))
    s5 = g["sales"]["5y"]
    if ok(s5) and s5 < 0.05:
        R.append(_risk("Business", "Low revenue growth", "medium", "high", f"5y sales CAGR {pct(s5)}%",
                       "growth below inflation", "statements"))
    blob = f"{ds.get('about') or ''} {ds.get('key_points') or ''} {' '.join(tj.get('snapshot', []))}".lower()
    for pat in CONCENTRATION:
        m = re.search(pat, blob)
        if m:
            R.append(_risk("Business", "Customer / dependency concentration", "medium", "medium",
                           f"disclosure mentions '{m.group(0)}'", "loss or renegotiation of a key account", "company profile"))
            break
    for f in tj.get("forensics", []):
        if f["status"] == "negative" and f["check"] in ("Sales Growth", "Margin Stability", "Capex vs ROCE", "Revenue Recognition", "Depreciation Effect"):
            R.append(_risk("Business" if f["check"] != "Revenue Recognition" else "Cash flow", f"Third-party flag: {f['check']}",
                           "medium" if f["check"] == "Revenue Recognition" else "low", "medium", f["detail"],
                           "confirm in next annual report", "Tijori forensics"))
    for con in (ds.get("third_party", {}).get("screener") or {}).get("cons", [])[:4]:
        R.append(_risk("Business", "Screener checklist con", "low", "medium", con, "-", "Screener.in (machine-generated)"))

    # ---------------- execution
    cw = bal["cwip_to_fixed_assets"]
    if ok(cw) and cw > 0.3:
        R.append(_risk("Execution", "Large capex programme under construction", "medium", "medium",
                       f"CWIP is {pct(cw, 0)}% of fixed assets", "commissioning delays or cost overruns", "balance sheet"))
        O.append({"type": "Capacity", "opportunity": "Capacity coming on stream", "evidence": f"CWIP {pct(cw, 0)}% of net block",
                  "timing": "1-3 years", "source": "balance sheet"})
    for it in sent.get("items", []):
        t = it.get("title", "").lower()
        if any(w in t for w in ("guidance cut", "cuts guidance", "cancel", "delay")):
            R.append(_risk("Execution", "Execution / guidance setback", "medium", "medium", f"{it.get('date')}: {it['title']}",
                           "next quarter delivery vs guidance", it.get("source")))

    # ---------------- valuation
    peg = rel.get("peg")
    if ok(peg) and peg > 2:
        R.append(_risk("Valuation", "Expensive relative to growth", "high" if peg > 3 else "medium", "medium",
                       f"PEG {peg:.1f} (P/E {rel['pe_ttm']:.1f} vs base EPS CAGR {pct(rel['eps_cagr_5y_base'])}%)",
                       "earnings growth slows while multiple stays high", "model"))
    mos = val.get("margin_of_safety")
    if ok(mos) and mos < -0.2:
        R.append(_risk("Valuation", "Price above base-case intrinsic value", "high" if mos < -0.4 else "medium", "medium",
                       f"base DCF value is {pct(-mos, 0)}% below price", "multiple compression", "model"))
    rd = val.get("reverse_dcf") or {}
    bg = fc["scenarios"]["base"]["cagr_5y"]["sales"]
    if ok(rd.get("implied_growth_5y")) and ok(bg) and rd["implied_growth_5y"] > bg + 0.05:
        R.append(_risk("Valuation", "Market expectations exceed model base case", "medium", "medium",
                       f"price implies {pct(rd['implied_growth_5y'])}% growth vs base {pct(bg)}%", "growth misses", "reverse DCF"))
    if ok(rd.get("implied_growth_5y")) and ok(bg) and rd["implied_growth_5y"] < bg - 0.04:
        O.append({"type": "Valuation", "opportunity": "Market pricing in less growth than the base case",
                  "evidence": f"implied {pct(rd['implied_growth_5y'])}% vs base {pct(bg)}%", "timing": "re-rating as delivery continues",
                  "source": "reverse DCF"})
    for w in val.get("warnings", []):
        R.append(_risk("Valuation", "Model sensitivity", "low", "high", w, "-", "model"))

    # ---------------- market / macro
    st = (ds.get("market") or {}).get("stats") or {}
    if ok(st.get("volatility_1y")) and st["volatility_1y"] > 0.4:
        R.append(_risk("Market / macro", "High price volatility", "medium", "high", f"1y annualised volatility {pct(st['volatility_1y'], 0)}%",
                       "drawdown > 25%", "price history"))
    if any(k in text for k in FX_EXPOSED) and ds["country"] == "IN":
        R.append(_risk("Market / macro", "Currency exposure (exports)", "low", "medium", "export-oriented sector",
                       "sharp INR appreciation", "sector classification"))
    if "cable" in text or "wire" in text or "copper" in text or "metal" in text:
        R.append(_risk("Market / macro", "Raw-material price swings", "medium", "medium", "commodity-linked input costs (e.g. copper/aluminium)",
                       "input-cost spike not passed through", "sector classification"))
    lev_beta = val.get("cost_of_capital", {}).get("levered_beta")
    if ok(lev_beta) and lev_beta > 1.3:
        R.append(_risk("Market / macro", "High systematic risk", "low", "medium", f"levered beta {lev_beta:.2f}", "-", "model"))

    # ---------------- data quality
    for w in ds.get("quality", {}).get("warnings", []):
        R.append(_risk("Data", "Data-quality warning", "low", "medium", w, "refresh data", "validation"))
    if (ds.get("quality") or {}).get("completeness", 1) < 0.6:
        hard.append("Data completeness below 60%")

    # ---------------- opportunities
    bull = fc["scenarios"]["bull"]
    O.append({"type": "Growth", "opportunity": "Bull-case execution", "evidence":
              f"bull case: sales CAGR {pct(bull['cagr_5y']['sales'])}%, EPS CAGR {pct(bull['cagr_5y']['eps'])}%",
              "timing": "5 years", "source": "forecast model"})
    if ok(mg["opm_trend_per_year"]) and mg["opm_trend_per_year"] > 0.005:
        O.append({"type": "Margins", "opportunity": "Operating leverage / margin expansion",
                  "evidence": f"margin trending {mg['opm_trend_per_year'] * 100:+.1f} pts/yr", "timing": "ongoing", "source": "statements"})
    for w in tj.get("what_to_watch", [])[:5]:
        O.append({"type": "Catalyst", "opportunity": w["title"], "evidence": w["detail"], "timing": w["window"], "source": "Tijori 'what to watch'"})
    if tj.get("scenarios", {}).get("bull"):
        O.append({"type": "Third-party thesis", "opportunity": "Bull case (Tijori)", "evidence": tj["scenarios"]["bull"], "timing": "5 years", "source": "Tijori"})
    for it in sent.get("items", []):
        if it.get("sentiment", 0) > 0.4 and it.get("event_type") in ("order_win", "capacity_capex", "m_and_a", "rating"):
            O.append({"type": "Event", "opportunity": it["title"], "evidence": f"{it.get('date')} · {it.get('source')}",
                      "timing": "near term", "source": it.get("source"), "url": it.get("url")})
    inst = (sent.get("components") or {}).get("institutional_flow")
    if ok(inst) and inst > 20:
        O.append({"type": "Flows", "opportunity": "Institutional accumulation", "evidence": f"FII+DII stake rising (flow score {inst})",
                  "timing": "ongoing", "source": "shareholding pattern"})
    if ok(mos) and mos > 0.2:
        O.append({"type": "Valuation", "opportunity": "Margin of safety vs base-case value", "evidence": f"base value {pct(mos, 0)}% above price",
                  "timing": "-", "source": "DCF"})
    for pro in (ds.get("third_party", {}).get("screener") or {}).get("pros", [])[:4]:
        O.append({"type": "Checklist", "opportunity": pro, "evidence": "Screener machine-generated pro", "timing": "-", "source": "Screener.in"})

    R.sort(key=lambda x: (-SEV[x["severity"]], x["class"]))
    weight = sum(SEV[r["severity"]] for r in R if r["class"] != "Data")
    risk_score = max(0.0, 100.0 - weight * 4.0)  # higher = safer
    return {"risks": R, "opportunities": O[:20], "hard_warnings": sorted(set(hard)),
            "risk_score": round(risk_score, 1),
            "by_class": {c: sum(1 for r in R if r["class"] == c) for c in sorted({r["class"] for r in R})}}

"""Business-quality and management-quality assessments.

Every criterion records its evidence and what kind of evidence it is:
  documented_fact      - figure from filings / exchange data
  third_party          - research platform or community commentary
  model_inference      - derived by this engine
Missing evidence is excluded from the score and listed as a caveat (absence of evidence is not
proof of poor quality).
"""
from __future__ import annotations

import re

from ..util import div, mean, ok, pct, scale, slope, vals, wavg

MOAT_TERMS = ["market leader", "leadership", "largest", "no. 1", "number one", "dominant", "brand",
              "patent", "network effect", "switching cost", "distribution network", "market share",
              "pricing power", "moat", "entry barrier", "licen", "monopoly", "duopoly", "integrated"]
GOV_NEG = ["auditor resign", "resignation of auditor", "sebi order", "show cause", "fraud", "forensic audit",
           "pledge", "invocation", "default", "insolvency", "nclt", "raid", "search and seizure",
           "qualified opinion", "related party", "penalty"]


_CO_WORDS = {"ltd", "limited", "india", "the", "and", "of", "industries", "corporation", "company", "co", "inc", "corp"}


def _subject_names(ds: dict) -> set[str]:
    cid = str(ds.get("company_id") or "")
    words = [w for w in re.findall(r"[a-z0-9&]+", str(ds.get("name") or "").lower()) if w not in _CO_WORDS]
    out = {cid.split(":")[-1].lower()} if cid else set()
    if words:
        out.add(words[0])
        out.add(" ".join(words[:2]))
    return {n for n in out if len(n) >= 3}


def _governance_hit(ev: dict, ds: dict) -> dict | None:
    """A red-flag term in the company's own exchange filing, or in a news headline that is about this company.

    News feeds are matched by name, so a story about another company that merely mentions this one (an exchange
    suspending some other firm's shares, a lender to an insolvent borrower) must not count against it.
    """
    title = re.sub(r"<!\[CDATA\[|\]\]>", "", str(ev.get("title") or ""))
    low_title = title.lower()
    news = ev.get("kind") == "news"
    text = low_title if news else f"{low_title} {str(ev.get('summary') or '').lower()}"
    term = next((t for t in GOV_NEG if t in text), None)
    if not term:
        return None
    if news:
        names = _subject_names(ds)
        if not any(re.search(r"\b" + re.escape(n) + r"\b", low_title) for n in names):
            return None
        m = re.match(r"^\s*([\w&.\- ]{2,40}?)['’]s\b", title)
        if m and not any(n in m.group(1).lower() for n in names):
            return None  # "SpiceJet's ..." - another company is the subject
    return {"term": term, "title": title, "date": ev.get("date"), "url": ev.get("url"),
            "source": "news" if news else "filing"}


def _crit(name, value, score, weight, evidence, kind, source=None):
    return {"criterion": name, "value": value, "score": None if score is None else round(score, 1),
            "weight": weight, "evidence": evidence, "evidence_type": kind, "source": source}


def _text_blob(ds: dict) -> str:
    tj = (ds.get("third_party") or {}).get("tijori") or {}
    parts = [ds.get("about") or "", ds.get("key_points") or "", " ".join(tj.get("snapshot", [])), tj.get("description", "")]
    return " ".join(parts).lower()


def business_quality(ds: dict, diag: dict) -> dict:
    A = ds["annual"]
    r, mg, cash, bal, g = diag["returns"], diag["margins"], diag["cash"], diag["balance"], diag["growth"]
    fin = ds.get("is_financial")
    C = []
    if fin:
        C.append(_crit("Return on equity (5y avg)", pct(r["roe_5y_avg"]), scale(r["roe_5y_avg"], 0.08, 0.20), 30,
                       f"5y avg ROE {pct(r['roe_5y_avg'])}%", "documented_fact", "Screener/SEC"))
    else:
        C.append(_crit("Return on capital employed (5y avg)", pct(r["roce_5y_avg"]), scale(r["roce_5y_avg"], 0.08, 0.30), 25,
                       f"5y avg ROCE {pct(r['roce_5y_avg'])}%, latest {pct(r['roce_latest'])}%", "documented_fact", "statements"))
        mn = r.get("roce_min_5y")
        C.append(_crit("ROCE consistency (worst year in 5)", pct(mn), scale(mn, 0.05, 0.22), 10,
                       f"lowest ROCE in last 5 years {pct(mn)}%", "documented_fact", "statements"))
        C.append(_crit("Operating margin level", pct(mg["opm_latest"]), scale(mg["opm_latest"], 0.05, 0.28), 10,
                       f"EBITDA margin {pct(mg['opm_latest'])}% (industry context matters)", "documented_fact", "statements"))
        C.append(_crit("Margin stability", pct(mg["opm_volatility"]), scale(mg["opm_volatility"], 0.08, 0.01), 10,
                       f"std-dev of 10y EBITDA margin {pct(mg['opm_volatility'])} pts", "model_inference", "statements"))
        C.append(_crit("Cash conversion (CFO/EBITDA, 5y)", pct(cash["cfo_to_ebitda_5y"], 0),
                       scale(cash["cfo_to_ebitda_5y"], 0.45, 0.9), 15,
                       f"{pct(cash['cfo_to_ebitda_5y'], 0)}% of EBITDA became operating cash", "documented_fact", "cash flow statement"))
        C.append(_crit("Capital intensity (capex/sales)", pct(cash["capex_to_sales_5y"]),
                       scale(cash["capex_to_sales_5y"], 0.15, 0.02), 5,
                       f"5y capex {pct(cash['capex_to_sales_5y'])}% of sales", "documented_fact", "cash flow statement"))
        C.append(_crit("Balance-sheet strength (debt/equity)", bal["debt_to_equity"], scale(bal["debt_to_equity"], 1.5, 0.0), 10,
                       f"debt/equity {bal['debt_to_equity']:.2f}" if ok(bal["debt_to_equity"]) else "n/a", "documented_fact", "balance sheet"))
        wct = diag["working_capital"]["wc_days_trend"]
        C.append(_crit("Working-capital discipline", wct, scale(wct, 8, -3), 5,
                       f"working-capital days trend {wct:+.1f}/yr" if ok(wct) else "n/a", "model_inference", "ratios"))
    yrs = g["years_of_sales_growth_last10"]
    n = len([x for x in g["sales_yoy"][-10:] if ok(x)])
    C.append(_crit("Growth consistency", f"{yrs}/{n} years", scale(yrs / n if n else None, 0.4, 0.9), 10,
                   f"revenue grew in {yrs} of the last {n} years", "documented_fact", "statements"))

    blob = _text_blob(ds)
    hits = sorted({t for t in MOAT_TERMS if t in blob})
    C.append(_crit("Competitive-advantage signals in disclosures", ", ".join(hits) or "none found",
                   min(100, 40 + 15 * len(hits)) if hits else None, 5,
                   ("Company/third-party descriptions mention: " + ", ".join(hits)) if hits else
                   "No explicit moat language found (absence is not evidence of no moat)", "third_party", "company profile / Tijori"))

    tj = (ds.get("third_party") or {}).get("tijori") or {}
    neg = [f for f in tj.get("forensics", []) if f["status"] == "negative" and f["check"] in
           ("Margin Stability", "ROCE Strength", "Sales Growth", "Capex vs ROCE", "Working Capital", "Balance Sheet Strength")]
    pos = [f for f in tj.get("forensics", []) if f["status"] == "positive" and f["check"] in
           ("Margin Stability", "ROCE Strength", "Sales Growth", "Capex vs ROCE", "Working Capital", "Balance Sheet Strength")]
    if neg or pos:
        C.append(_crit("Third-party forensic checks (Tijori)", f"{len(pos)} positive / {len(neg)} negative",
                       100 * len(pos) / (len(pos) + len(neg)), 5,
                       "; ".join(f"{f['check']}: {f['detail']}" for f in (neg + pos)[:6]), "third_party", "Tijori Finance"))

    score = wavg((c["score"], c["weight"]) for c in C)
    missing = [c["criterion"] for c in C if c["score"] is None]
    return {"score": round(score, 1) if ok(score) else None, "rating": _rating(score), "criteria": C,
            "caveats": ([f"Not scored for lack of data: {', '.join(missing)}"] if missing else []) +
                       ["Margin and return thresholds are cross-industry; compare with sector peers before concluding."]}


def management_quality(ds: dict, diag: dict, sentiment: dict | None = None, coc: float | None = None,
                       commentary: dict | None = None) -> dict:
    A = ds["annual"]
    sh = ds.get("shareholding") or {}
    C = []
    prom = [x for x in sh.get("promoters", []) if ok(x)]
    if prom:
        C.append(_crit("Promoter / insider ownership", f"{prom[-1]:.1f}%", scale(prom[-1], 20, 60), 10,
                       f"promoters hold {prom[-1]:.1f}%", "documented_fact", "exchange shareholding pattern"))
        if len(prom) >= 5:
            ch = prom[-1] - prom[-5]
            C.append(_crit("Promoter holding change (~4 quarters)", f"{ch:+.2f} pts", scale(ch, -3, 0.5), 15,
                           f"promoter stake moved {ch:+.2f} percentage points", "documented_fact", "exchange shareholding pattern"))
    tj = (ds.get("third_party") or {}).get("tijori") or {}
    for f in tj.get("forensics", []):
        if f["check"] in ("Pledge", "Promoter Holding"):
            C.append(_crit(f"{f['check']} check", f["status"], {"positive": 90, "neutral": 60, "negative": 15}[f["status"]],
                           15 if f["check"] == "Pledge" else 5, f["detail"], "third_party", "Tijori forensics"))
    roe5 = diag["returns"]["roe_5y_avg"]
    if ok(roe5) and ok(coc):
        spread = roe5 - coc
        C.append(_crit("Capital allocation: ROE vs cost of equity", f"{pct(spread)} pts", scale(spread, -0.04, 0.12), 15,
                       f"5y avg ROE {pct(roe5)}% vs cost of equity {pct(coc)}%", "model_inference", "statements + CAPM"))
    # incremental return on capital over 5 years
    ebit, eq, debt = A["ebit"], A["equity"], A["borrowings"]
    if len(ebit) >= 6 and all(ok(x) for x in (ebit[-1], ebit[-6], eq[-1], eq[-6])):
        cap1 = eq[-1] + (debt[-1] or 0)
        cap0 = eq[-6] + (debt[-6] or 0)
        inc = div(ebit[-1] - ebit[-6], cap1 - cap0) if cap1 - cap0 > 0 else None
        if ok(inc):
            C.append(_crit("Incremental ROCE (5y)", pct(inc), scale(inc, 0.0, 0.3), 10,
                           f"each unit of new capital earned {pct(inc)}% EBIT", "model_inference", "statements"))
    dil = diag.get("dilution_cagr")
    if ok(dil):
        C.append(_crit("Shareholder dilution", f"{pct(dil)}%/yr", scale(dil, 0.05, 0.0), 10,
                       f"share count CAGR {pct(dil)}%", "documented_fact", "statements"))
    flags = diag.get("accounting_flags", [])
    cpat = diag["cash"]["cfo_to_pat_5y"]
    C.append(_crit("Accounting quality / cash backing of profits", pct(cpat, 0), scale(cpat, 0.5, 1.1), 15,
                   (f"5y CFO/PAT {pct(cpat, 0)}%" if ok(cpat) else "n/a") + (("; flags: " + "; ".join(flags)) if flags else ""),
                   "documented_fact", "cash flow statement"))
    # governance events
    gov_hits = []
    for ev in ds.get("events", []):
        hit = _governance_hit(ev, ds)
        if hit:
            gov_hits.append(hit)
    C.append(_crit("Governance events in disclosures/news", f"{len(gov_hits)} flagged",
                   max(0, 95 - 30 * len(gov_hits)), 15,
                   "; ".join(f"{h['date']}: {h['title'][:90]}" for h in gov_hits[:4]) or
                   "no governance red-flag terms in recent filings/news reviewed", "documented_fact", "exchange filings / news"))
    mgmt_changes = sum(1 for i in (sentiment or {}).get("items", []) if i.get("event_type") == "management_change")
    if mgmt_changes:
        C.append(_crit("Senior management turnover signals", mgmt_changes, max(20, 90 - 20 * mgmt_changes), 5,
                       f"{mgmt_changes} management-change disclosures in the review window", "documented_fact", "exchange filings"))
    payout = vals(A["payout"][-5:])
    if payout:
        C.append(_crit("Dividend consistency", f"{len([p for p in payout if p > 0])}/{len(payout)} years",
                       100 * len([p for p in payout if p > 0]) / len(payout), 5,
                       f"average payout {pct(mean(payout))}%", "documented_fact", "statements"))
    g = diag["growth"]
    pg, sg = g["net_profit"]["5y"], g["sales"]["5y"]
    if ok(pg) and ok(sg):
        C.append(_crit("Execution: profit growth vs sales growth", f"{pct(pg)}% vs {pct(sg)}%", scale(pg - sg, -0.08, 0.05), 10,
                       "profits compounding at least as fast as revenue indicates operating discipline", "model_inference", "statements"))

    ex = (commentary or {}).get("execution") or {}
    if ok(ex.get("score")):
        cnt = ex.get("counts") or {}
        cuts = [r for r in ex.get("revisions", []) if r["direction"] == "cut"]
        C.append(_crit("Delivery on past guidance & commitments (earnings calls)", ex.get("rating"), ex["score"], 20,
                       f"{cnt.get('delivered', 0)} delivered, {cnt.get('partly', 0)} partly, {cnt.get('missed', 0)} missed, "
                       f"{cnt.get('delayed', 0)} delayed, {cnt.get('on_track', 0)} on track"
                       + (f"; guidance cut {len(cuts)} time(s)" if cuts else "")
                       + " - statements from the last few earnings calls checked against reported results and later calls",
                       "model_inference", "earnings-call transcripts + reported results"))
    ol = (commentary or {}).get("outlook") or {}
    if ok(ol.get("score")):
        n = ol.get("counts") or {}
        C.append(_crit("Outlook statements vs later quarterly results", ol.get("rating"), ol["score"], 10,
                       f"{n.get('borne_out', 0) + n.get('beat', 0)} borne out, {n.get('mixed', 0)} mixed, "
                       f"{n.get('not_borne_out', 0)} not borne out" + (f"; {ol['bias']}" if ol.get("bias") else "")
                       + " - guidance and 'margins/demand will improve' statements checked against the quarters that followed",
                       "model_inference", "earnings-call transcripts + quarterly results"))
    score = wavg((c["score"], c["weight"]) for c in C)
    caveats = ["Management quality is inferred from documented outcomes and disclosures; "
               "interviews/scuttlebutt (Fisher) are not automated."]
    if not prom:
        caveats.append("No promoter/insider ownership data for this market in the connected sources.")
    return {"score": round(score, 1) if ok(score) else None, "rating": _rating(score), "criteria": C,
            "governance_flags": gov_hits, "caveats": caveats}


def _rating(score) -> str:
    if not ok(score):
        return "insufficient data"
    return "high" if score >= 70 else "good" if score >= 55 else "average" if score >= 40 else "weak"

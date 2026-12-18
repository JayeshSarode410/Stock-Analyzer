"""Per-company research dossier: a compact, presentation-ready digest of one analysis run.

Used by the Top-5 picker's detailed analysis view and by the slide-deck export, so both show the same
numbers as the full company report. Nothing is recomputed here; values are selected and labelled.
"""
from __future__ import annotations

from ..util import ok

SEV = {"high": 0, "medium": 1, "low": 2}
FACTOR_LABELS = {
    "business_quality": "Business quality", "management_quality": "Management quality", "future_growth": "Future growth",
    "financial_strength": "Financial strength", "valuation": "Valuation", "investor_lenses": "Investor checklists (4 lenses)",
    "sentiment": "Sentiment", "risk": "Risk (higher = safer)",
}
LENS_ORDER = ("lynch", "basant", "damodaran", "fisher")
LENS_NAMES = {"lynch": "Peter Lynch", "basant": "Basant Maheshwari", "damodaran": "Aswath Damodaran", "fisher": "Philip Fisher"}


def _g(d, *path, default=None):
    for p in path:
        if not isinstance(d, dict):
            return default
        d = d.get(p)
    return default if d is None else d


def _last(a):
    return a[-1] if isinstance(a, list) and a else None


def _crit(rows: list, n: int | None = None) -> list[dict]:
    out = [{"criterion": c.get("criterion"), "value": c.get("value"), "score": c.get("score"), "weight": c.get("weight"),
            "evidence": c.get("evidence"), "evidence_type": c.get("evidence_type")} for c in (rows or [])]
    return out[:n] if n else out


def build(run: dict) -> dict:
    ds = run.get("dataset") or {}
    fin = run.get("financials") or {}
    fc = run.get("forecast") or {}
    val = run.get("valuation") or {}
    mult = run.get("multiples") or {}
    sent = run.get("sentiment") or {}
    bq, mq = run.get("business_quality") or {}, run.get("management_quality") or {}
    risk = run.get("risk") or {}
    fs = run.get("factor_scores") or {}
    com = run.get("committee") or {}
    mkt = ds.get("market") or {}
    tp = ds.get("third_party") or {}
    tij, scr, vp = tp.get("tijori") or {}, tp.get("screener") or {}, tp.get("valuepickr") or {}
    sh = ds.get("shareholding") or {}
    price = val.get("price") or mkt.get("price")

    factors = fs.get("factors") or {}
    weights = fs.get("weights") or {}
    scorecard = [{"factor": k, "label": FACTOR_LABELS.get(k, k), "score": factors.get(k), "weight": weights.get(k),
                  "contribution": (factors[k] * weights[k]) if ok(factors.get(k)) and ok(weights.get(k)) else None}
                 for k in FACTOR_LABELS]

    lenses = []
    for k in LENS_ORDER:
        L = (run.get("lenses") or {}).get(k) or {}
        crit = sorted(_crit(L.get("criteria")), key=lambda c: -(c.get("weight") or 0))
        lenses.append({"key": k, "name": LENS_NAMES[k], "title": L.get("title"), "score": L.get("score"),
                       "verdict": L.get("verdict"), "conclusion": L.get("conclusion"), "confidence": L.get("confidence"),
                       "category": L.get("category"), "criteria": crit, "limitations": L.get("limitations") or []})

    scen = fc.get("scenarios") or {}

    def scen_rows(name):
        s = scen.get(name) or {}
        rows = s.get("rows") or {}
        return {"cagr_5y": s.get("cagr_5y") or {}, "avg_ebitda_margin": s.get("avg_ebitda_margin"),
                "sales": rows.get("sales"), "ebitda_margin": rows.get("ebitda_margin"), "pat": rows.get("pat"),
                "eps": rows.get("eps"), "roce": rows.get("roce"), "fcf": rows.get("fcf")}

    hist = fc.get("history") or {}
    vs = val.get("scenarios") or {}
    mc = val.get("monte_carlo") or {}
    rd = val.get("reverse_dcf") or {}

    risks = sorted(risk.get("risks") or [], key=lambda r: SEV.get(r.get("severity"), 3))
    bulls = [o.get("opportunity") + (f" - {o['evidence']}" if o.get("evidence") else "") for o in risk.get("opportunities") or []]
    bears = [r.get("risk") + (f" - {r['evidence']}" if r.get("evidence") else "") for r in risks if r.get("severity") in ("high", "medium")]

    return {
        "company_id": run.get("company_id"), "name": run.get("name"), "run_id": run.get("_id"),
        "as_of": run.get("data_cutoff"), "sector": ds.get("sector"), "industry": ds.get("industry"),
        "about": ds.get("about"), "website": ds.get("website"), "is_financial": ds.get("is_financial"),
        "currency": ds.get("currency"), "unit": ds.get("unit"), "basis": ds.get("basis"),
        "market": {"price": price, "market_cap": mkt.get("market_cap"), "high_52w": mkt.get("high_52w"),
                   "low_52w": mkt.get("low_52w"), "dividend_yield": mkt.get("dividend_yield"), "price_source": mkt.get("price_source")},
        "summary": {"overall": fs.get("overall"), "philosophy_average": fs.get("philosophy_average"),
                    "research_priority": com.get("research_priority"), "confidence": com.get("confidence"),
                    "committee": com.get("summary"), "narrative": (com.get("narrative") or {}).get("summary"),   # plain text for the deck and report
                    "disagreements": com.get("disagreements") or [], "questions": com.get("unresolved_questions") or []},
        "scorecard": scorecard,
        "lenses": lenses,
        "financials": {
            "sales_cagr": _g(fin, "growth", "sales"), "profit_cagr": _g(fin, "growth", "net_profit"), "eps_cagr": _g(fin, "growth", "eps"),
            "years_sales_growth_10": _g(fin, "growth", "years_of_sales_growth_last10"),
            "opm_latest": _g(fin, "margins", "opm_latest"), "opm_5y": _g(fin, "margins", "opm_5y_avg"),
            "opm_volatility": _g(fin, "margins", "opm_volatility"), "net_margin": _g(fin, "margins", "net_margin_latest"),
            "roce_latest": _g(fin, "returns", "roce_latest"), "roce_5y": _g(fin, "returns", "roce_5y_avg"),
            "roe_latest": _g(fin, "returns", "roe_latest"), "roe_5y": _g(fin, "returns", "roe_5y_avg"),
            "cfo_to_ebitda_5y": _g(fin, "cash", "cfo_to_ebitda_5y"), "cfo_to_pat_5y": _g(fin, "cash", "cfo_to_pat_5y"),
            "fcf_5y_sum": _g(fin, "cash", "fcf_5y_sum"), "fcf_positive_years_5y": _g(fin, "cash", "fcf_positive_years_5y"),
            "debt_to_equity": _g(fin, "balance", "debt_to_equity"), "net_debt_to_ebitda": _g(fin, "balance", "net_debt_to_ebitda"),
            "interest_coverage": _g(fin, "balance", "interest_coverage"),
            "wc_days": _g(fin, "working_capital", "wc_days_latest"), "receivable_days": _g(fin, "working_capital", "receivable_days_latest"),
            "dilution_cagr": fin.get("dilution_cagr"), "accounting_flags": fin.get("accounting_flags") or [],
        },
        "forecast": {"years": fc.get("years") or [], "history": hist, "unit": fc.get("unit"),
                     "bear": scen_rows("bear"), "base": scen_rows("base"), "bull": scen_rows("bull"),
                     "assumptions": fc.get("assumptions") or [], "ml_point": _g(fc, "ml", "point"),
                     "ml_estimates": _g(fc, "ml", "estimates", default={}),
                     "tijori_forward_eps_cagr": _g(fc, "external_estimates", "tijori_forward_eps_cagr_5y")},
        "valuation": {"method": val.get("method"), "price": price, "currency": val.get("currency"),
                      "bear": _g(vs, "bear", "per_share"), "base": _g(vs, "base", "per_share") or val.get("intrinsic_value_per_share"),
                      "bull": _g(vs, "bull", "per_share"), "margin_of_safety": val.get("margin_of_safety"),
                      "upside_bear": val.get("upside_bear"), "upside_bull": val.get("upside_bull"),
                      "wacc": _g(val, "cost_of_capital", "wacc") or _g(val, "cost_of_capital", "cost_of_equity"),
                      "terminal_growth": _g(val, "inputs", "terminal_growth"),
                      "implied_growth_5y": rd.get("implied_growth_5y"), "reverse_dcf": rd.get("interpretation"),
                      "mc_prob_above_price": mc.get("prob_above_price"), "mc_percentiles": mc.get("percentiles") or {},
                      "peg1_fair_value": mult.get("peg1_fair_value"), "warnings": val.get("warnings") or []},
        "multiples": {k: mult.get(k) for k in ("pe_ttm", "pe_forward", "peg", "peg_third_party", "ev_ebitda", "price_to_book",
                                                "price_to_sales", "earnings_yield", "fcf_yield", "dividend_yield")},
        "business_quality": {"score": bq.get("score"), "rating": bq.get("rating"), "criteria": _crit(bq.get("criteria")),
                             "caveats": bq.get("caveats") or []},
        "management_quality": {"score": mq.get("score"), "rating": mq.get("rating"), "criteria": _crit(mq.get("criteria")),
                               "governance_flags": mq.get("governance_flags") or [], "caveats": mq.get("caveats") or []},
        "ownership": {"as_of": _last(sh.get("labels")), "promoters": _last(sh.get("promoters")), "fiis": _last(sh.get("fiis")),
                      "diis": _last(sh.get("diis")), "public": _last(sh.get("public"))},
        "sentiment": {"score": sent.get("score"), "label": sent.get("label"), "components": sent.get("components") or {},
                      "evidence_strength": sent.get("evidence_strength"), "notes": sent.get("momentum_notes") or [],
                      "items": [{k: i.get(k) for k in ("title", "summary", "date", "url", "source", "sentiment")}
                                for i in (sent.get("items") or [])[:6]]},
        "risks": [{k: r.get(k) for k in ("class", "risk", "severity", "likelihood", "evidence", "monitoring_trigger")} for r in risks],
        "opportunities": [{k: o.get(k) for k in ("type", "opportunity", "evidence", "timing")} for o in risk.get("opportunities") or []],
        "risk_score": risk.get("risk_score"), "hard_warnings": risk.get("hard_warnings") or [],
        "thesis": {"bull": bulls[:6] + [f"Screener: {p}" for p in (scr.get("pros") or [])[:2]],
                   "bear": bears[:6] + [f"Screener: {c}" for c in (scr.get("cons") or [])[:2]]},
        "tijori": {"snapshot": (tij.get("snapshot") or [])[:6], "what_to_watch": (tij.get("what_to_watch") or [])[:5],
                   "forensics": tij.get("forensics") or [], "scenarios": tij.get("scenarios") or {},
                   "url": _g(tij, "provenance", "url")} if tij else None,
        "valuepickr": {"title": vp.get("title"), "url": vp.get("url"), "posts": vp.get("posts_count"),
                       "last_posted_at": vp.get("last_posted_at")} if vp else None,
        "data_quality": {"completeness": _g(ds, "quality", "completeness"), "warnings": _g(ds, "quality", "warnings", default=[]),
                         "source_errors": ds.get("source_errors") or {}},
        "sources": sorted({p.get("source") for p in ds.get("provenance") or [] if p.get("source")}),
        "commentary": commentary_digest(run.get("commentary")),
    }


def commentary_digest(c: dict | None) -> dict | None:
    """Earnings-call commentary and the said-vs-did record, trimmed for the dossier, deck and assistant."""
    if not c or not c.get("available"):
        return {"available": False, "caveats": (c or {}).get("caveats") or []} if c else None
    ex = c.get("execution") or {}
    order = {"missed": 0, "delayed": 1, "partly": 2, "behind": 3, "delivered": 4, "on_track": 5, "pending": 6,
             "no_follow_up": 7, "not_verifiable": 8}
    checks = sorted(ex.get("checks") or [], key=lambda x: (order.get(x.get("outcome"), 9), x.get("type") != "guidance"))
    latest = c.get("latest") or {}
    return {
        "available": True, "summary": c.get("summary"), "latest_summary": c.get("latest_summary"),
        "latest": {k: latest.get(k) for k in ("label", "date", "tone", "themes", "analyst_focus", "highlights", "concerns",
                                              "guidance", "more_talk_about", "less_talk_about", "url")},
        "quarters": [{k: q.get(k) for k in ("label", "date", "tone", "themes", "analyst_focus", "highlights", "concerns", "guidance",
                                            "commitments", "more_talk_about", "less_talk_about", "url")} for q in c.get("quarters") or []],
        "tone_trend": c.get("tone_trend"),
        "execution": {"score": ex.get("score"), "rating": ex.get("rating"), "counts": ex.get("counts") or {},
                      "revisions": ex.get("revisions") or [], "labels": ex.get("labels") or {},
                      "checks": [{k: x.get(k) for k in ("type", "metric", "scope", "said_in", "said_on", "quote", "speaker", "low",
                                                        "high", "unit", "target", "actual", "checked_against", "outcome", "update",
                                                        "revision", "note", "reason", "judged_by", "times_repeated")}
                                 for x in checks]} if ex else None,
        "outlook": c.get("outlook"),
        "sources": c.get("sources") or [], "caveats": c.get("caveats") or [],
    }

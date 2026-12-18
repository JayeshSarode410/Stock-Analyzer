"""Factor scoring and top-five shortlist selection.

Default weights follow the blueprint and are versioned; they are starting defaults, not validated
predictive coefficients. Hard warnings act as eligibility gates instead of being averaged away.
"""
from __future__ import annotations

import numpy as np

from ..util import clamp, mean, ok, pct, scale, wavg

WEIGHTS_VERSION = "w-2026.12b"
# investor_lenses = average fit with the Lynch / Basant Maheshwari / Damodaran / Fisher checklists, so the
# philosophies the app is built on count in the ranking instead of being shown alongside it.
DEFAULT_WEIGHTS = {
    "business_quality": 0.18,
    "management_quality": 0.14,
    "future_growth": 0.17,
    "financial_strength": 0.13,
    "valuation": 0.13,
    "investor_lenses": 0.15,
    "sentiment": 0.06,
    "risk": 0.04,
}
# exact name match on these keys; anything else counts as zero weight
FACTORS = tuple(DEFAULT_WEIGHTS)


def factor_scores(ds, diag, fc, val, rel, bq, mq, risk, sent, lenses, weights=None) -> dict:
    w = {**DEFAULT_WEIGHTS, **{k: v for k, v in (weights or {}).items() if k in DEFAULT_WEIGHTS}}
    tot = sum(w.values()) or 1.0
    w = {k: v / tot for k, v in w.items()}
    base = fc["scenarios"]["base"]["cagr_5y"]
    growth = wavg([(scale(base["sales"], 0.0, 0.22), 0.4), (scale(base["eps"], 0.0, 0.28), 0.6)])
    b = diag["balance"]
    fs = wavg([
        (scale(b["debt_to_equity"], 1.5, 0.0) if not ds.get("is_financial") else None, 0.35),
        (scale(b["interest_coverage"], 1.5, 12) if not ds.get("is_financial") else None, 0.25),
        (scale(diag["cash"]["cfo_to_ebitda_5y"], 0.4, 0.95) if not ds.get("is_financial") else None, 0.25),
        (scale(diag["returns"]["roe_5y_avg"], 0.08, 0.2) if ds.get("is_financial") else None, 0.5),
        (100.0 if ok(b["net_debt"]) and b["net_debt"] < 0 else 50.0, 0.15),
    ])
    mos = val.get("margin_of_safety")
    pab = (val.get("monte_carlo") or {}).get("prob_above_price")
    valuation = wavg([(scale(mos, -0.5, 0.4), 0.5), (scale(rel.get("peg"), 3.0, 0.8), 0.25), (scale(pab, 0.15, 0.8), 0.25)])
    sentiment = clamp(50 + (sent.get("score") or 0) / 2, 0, 100)
    philosophy = mean([lenses[k].get("score") for k in lenses])
    scores = {
        "business_quality": bq.get("score"),
        "management_quality": mq.get("score"),
        "future_growth": growth,
        "financial_strength": fs,
        "valuation": valuation,
        "investor_lenses": philosophy,
        "sentiment": sentiment,
        "risk": risk.get("risk_score"),
    }
    overall = wavg((scores[k], w[k]) for k in scores)
    return {"factors": {k: (round(v, 1) if ok(v) else None) for k, v in scores.items()},
            "weights": w, "weights_version": WEIGHTS_VERSION,
            "overall": round(overall, 1) if ok(overall) else None,
            "philosophy_average": round(philosophy, 1) if ok(philosophy) else None}


def _expected(val: dict) -> dict:
    price = val.get("price")
    mc = (val.get("monte_carlo") or {}).get("percentiles") or {}
    sc = val.get("scenarios") or {}
    if not ok(price) or price <= 0:
        return {"expected_return_3y": None, "bear_downside": None, "range": None}
    med = mc.get("p50") or (sc.get("base") or {}).get("per_share")
    bear = (sc.get("bear") or {}).get("per_share")
    er = ((med / price) ** (1 / 3) - 1) if ok(med) and med > 0 else None  # value converges over ~3 years (assumption)
    return {"expected_return_3y": er,
            "bear_downside": (bear / price - 1) if ok(bear) else None,
            "range": [mc.get("p10"), mc.get("p90")] if mc else None,
            "note": "Assumes price converges to the median simulated value over ~3 years; highly uncertain."}


def risk_adjusted(r: dict) -> float:
    """Overall score minus a penalty when the bear-case value implies more than 25% downside."""
    overall = r["factor_scores"].get("overall")
    if not ok(overall):
        return float("-inf")
    dd = _expected(r["valuation"])["bear_downside"]
    penalty = 0 if not ok(dd) else max(0.0, -dd - 0.25) * 30  # heavy bear-case downside costs points
    return overall - penalty


_FIN = ("bank", "financ", "nbfc", "insurance", "asset management", "broking", "capital market", "housing finance",
        "lending", "investment compan", "exchange", "depositor")


def sector_group(sector: str | None) -> str:
    """Broad group used for the per-sector cap: banks, NBFCs, insurers, AMCs and brokers are all 'Financials'."""
    s = (sector or "Unknown").strip()
    low = s.lower()
    if any(k in low for k in _FIN):
        return "Financials"
    return s.split("-")[0].strip() or "Unknown"


def shortlist(results: list[dict], returns: dict[str, dict], top_n: int = 5, max_per_sector: int = 2,
              corr_limit: float = 0.8) -> dict:
    """results: per-company dicts with company_id, name, sector, factor_scores, risk, valuation, quality."""
    eligible, excluded = [], []
    for r in results:
        if r.get("error"):
            excluded.append({"company_id": r["company_id"], "reason": f"analysis failed: {r['error']}"})
            continue
        reasons = list(r["risk"].get("hard_warnings", []))
        if (r.get("quality") or {}).get("completeness", 1) < 0.6:
            reasons.append("insufficient data quality")
        if not ok(r["factor_scores"].get("overall")):
            reasons.append("could not compute an overall score")
        if reasons:
            excluded.append({"company_id": r["company_id"], "name": r.get("name"), "reason": "; ".join(sorted(set(reasons)))})
        else:
            eligible.append(r)

    key = risk_adjusted
    ranked = sorted(eligible, key=key, reverse=True)
    picks, sector_count, notes = [], {}, []
    for r in ranked:
        if len(picks) >= top_n:
            break
        sec = sector_group(r.get("sector"))
        if sector_count.get(sec, 0) >= max_per_sector:
            notes.append(f"{r['name']} skipped: already {max_per_sector} picks in {sec}")
            continue
        too_corr = None
        for p in picks:
            c = _corr(returns.get(r["company_id"]), returns.get(p["company_id"]))
            if ok(c) and c > corr_limit:
                too_corr = (p["name"], c)
                break
        if too_corr:
            notes.append(f"{r['name']} skipped: return correlation {too_corr[1]:.2f} with {too_corr[0]}")
            continue
        picks.append(r)
        sector_count[sec] = sector_count.get(sec, 0) + 1
    if len(picks) < top_n:
        for r in ranked:  # relax diversification if needed, but say so
            if len(picks) >= top_n:
                break
            if r not in picks:
                picks.append(r)
                notes.append(f"{r['name']} added after relaxing sector/correlation limits")

    table = []
    for i, r in enumerate(ranked, 1):
        exp = _expected(r["valuation"])
        table.append({"rank": i, "company_id": r["company_id"], "run_id": r.get("run_id"), "name": r["name"], "sector": r.get("sector"),
                      "overall": r["factor_scores"]["overall"], "risk_adjusted": round(key(r), 1), "factors": r["factor_scores"]["factors"],
                      "philosophy_average": r["factor_scores"].get("philosophy_average"),
                      "lens_scores": r.get("lens_scores"), "margin_of_safety": r["valuation"].get("margin_of_safety"),
                      "expected_return_3y": exp["expected_return_3y"], "bear_downside": exp["bear_downside"],
                      "sentiment": r.get("sentiment_label"), "selected": r in picks, "execution": r.get("execution"),
                      "risk_flags": [x["risk"] for x in r["risk"]["risks"] if x["severity"] == "high"][:3]})
    corr = _corr_matrix([p["company_id"] for p in picks], returns)
    shortfall = None
    if len(picks) < top_n:
        shortfall = f"Only {len(picks)} companies passed eligibility rules (see exclusions)."
    return {"ranked": table, "picks": [p["company_id"] for p in picks], "excluded": excluded, "notes": notes,
            "correlation": corr, "shortfall": shortfall,
            "reasons": {p["company_id"]: _reason(p) for p in picks}}


def _reason(r) -> list[str]:
    f = r["factor_scores"]["factors"]
    top = sorted([(k, v) for k, v in f.items() if ok(v)], key=lambda x: -x[1])[:3]
    out = [f"Strongest factors: " + ", ".join(f"{k.replace('_', ' ')} {v:.0f}" for k, v in top)]
    mos = r["valuation"].get("margin_of_safety")
    if ok(mos):
        out.append(f"Base-case margin of safety {pct(mos, 0)}%")
    hi = [x["risk"] for x in r["risk"]["risks"] if x["severity"] == "high"]
    out.append(("Key risks: " + "; ".join(hi[:2])) if hi else "No high-severity risks flagged")
    return out


def _corr(a: dict | None, b: dict | None):
    if not a or not b:
        return None
    common = sorted(set(a) & set(b))
    if len(common) < 60:
        return None
    x = np.array([a[d] for d in common])
    y = np.array([b[d] for d in common])
    if x.std() == 0 or y.std() == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def _corr_matrix(ids: list[str], returns: dict) -> dict:
    m = [[(1.0 if i == j else _corr(returns.get(a), returns.get(b))) for j, b in enumerate(ids)] for i, a in enumerate(ids)]
    return {"ids": ids, "matrix": [[(round(v, 2) if ok(v) else None) for v in row] for row in m]}

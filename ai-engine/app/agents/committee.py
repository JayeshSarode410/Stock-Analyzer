"""Investment committee: reconcile lens views, surface disagreement, rate confidence.

Deterministic synthesis always runs. When an LLM is configured it adds a narrative that is
constrained to the structured results (it cannot change any number).
"""
from __future__ import annotations

import json
import re

from ..util import ok, pct
from . import llm

LENS_NAMES = {"lynch": "Lynch", "basant": "Maheshwari", "damodaran": "Damodaran", "fisher": "Fisher"}

NARRATIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "bull_thesis": {"type": "string"},
        "bear_thesis": {"type": "string"},
        "disagreements": {"type": "array", "items": {"type": "string"}},
        "unresolved_questions": {"type": "array", "items": {"type": "string"}},
        "what_would_change_the_view": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "bull_thesis", "bear_thesis", "disagreements", "unresolved_questions",
                 "what_would_change_the_view"],
    "additionalProperties": False,
}


def _first_sentence(text: str) -> str:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", (text or "").strip())
    return parts[0] if parts else ""


def _drop_mixed_up(text: str, growth: dict) -> str:
    """Remove sentences that quote another scenario's growth rate as this one's ("the bear case assumes <base rate>")."""
    rates = {k: [g[m] * 100 for m in ("sales", "eps") if ok(g.get(m))] for k, g in growth.items()}
    near = lambda n, case: any(abs(n - r) < 0.11 for r in rates[case])  # noqa: E731
    kept = []
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text or ""):
        cases = [k for k in rates if re.search(rf"\b{k}(?:ish)?[- ]?(?:case|scenario)", sent, re.I)]
        nums = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s?%", sent)]
        wrong = [n for n in nums if cases and not any(near(n, c) for c in cases) and any(near(n, c) for c in rates)]
        if not wrong:
            kept.append(sent)
    return " ".join(kept)


def write_narrative(ds, diag, fc, val, rel, lenses: dict, bq, mq, risk, sent) -> dict | None:
    """The written bull / bear case, limited to numbers already computed. None when no AI model is available."""
    if not llm.available():
        return None
    growth = {k: fc["scenarios"][k]["cagr_5y"] for k in ("bear", "base", "bull")}
    price, worth = val.get("price"), val.get("intrinsic_value_per_share")
    gap = None                       # spelled out: small models read a -55% margin of safety as "55% above value"
    if ok(price) and ok(worth) and worth > 0:
        gap = f"The price is {abs(price / worth - 1) * 100:.0f}% {'above' if price > worth else 'below'} the base-case value per share."
    payload = {
        "company": ds["name"], "currency": ds["currency"], "unit": ds["unit"], "basis": ds["basis"],
        "financial_summary": diag["summary"],
        "forecast_next_5_years": {f"{k} case": f"In the {k} case, " + " and ".join(
            f"{label} {'grow' if g[m] >= 0 else 'shrink'} {abs(pct(g[m]))}% a year" if ok(g.get(m)) else f"no growth rate can be given for {label}"
            for m, label in (("sales", "sales"), ("eps", "earnings per share"))) + "." for k, g in growth.items()},
        "valuation": {"base_value_per_share": val.get("intrinsic_value_per_share"), "price": val.get("price"),
                      "price_compared_with_base_value": gap, "reverse_dcf": (val.get("reverse_dcf") or {}).get("interpretation"),
                      "scenarios": {k: v.get("per_share") for k, v in (val.get("scenarios") or {}).items()}},
        "multiples": {k: rel.get(k) for k in ("pe_ttm", "pe_forward", "peg", "ev_ebitda", "price_to_book")},
        "lenses": {k: {"score": v.get("score"), "conclusion": v["conclusion"]} for k, v in lenses.items()},
        "business_quality": {"score": bq.get("score"), "rating": bq.get("rating")},
        "management_quality": {"score": mq.get("score"), "rating": mq.get("rating")},
        "top_risks": [{"risk": r["risk"], "severity": r["severity"], "evidence": r["evidence"]} for r in risk["risks"][:8]],
        "opportunities": [{"opportunity": o["opportunity"], "evidence": o["evidence"]} for o in risk["opportunities"][:8]],
        "hard_warnings": risk.get("hard_warnings"),
        "sentiment": {"label": sent.get("label"), "score": sent.get("score")},
    }
    tj = (ds.get("third_party") or {}).get("tijori") or {}
    snippets = []
    if tj.get("snapshot"):
        snippets.append({"sid": "tijori_snapshot", "source": "Tijori", "doc_type": "third_party",
                         "text": "\n".join(tj["snapshot"])})
    if ds.get("about"):
        snippets.append({"sid": "company_profile", "source": "Screener profile", "doc_type": "third_party", "text": ds["about"]})
    res = llm.structured(
        "Act as an investment committee chair. Reconcile the four lens views, challenge the base case, "
        "and explain disagreements. Every number you mention must appear in the JSON data.",
        "Structured analysis results (computed by deterministic models):\n```json\n"
        + json.dumps(payload, default=str) + "\n```\n\nSupporting text:\n" + llm.evidence_block(snippets),
        NARRATIVE_SCHEMA,
    )
    if res:
        for key in ("summary", "bull_thesis", "bear_thesis"):
            res[key] = _drop_mixed_up(res.get(key), growth)
    return res


def synthesize(ds, diag, fc, val, rel, lenses: dict, bq, mq, risk, sent, factor_scores: dict,
               use_llm: bool = True) -> dict:
    scores = {k: v.get("score") for k, v in lenses.items()}
    valid = {k: s for k, s in scores.items() if ok(s)}
    disagreements = []
    keys = list(valid)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = keys[i], keys[j]
            if abs(valid[a] - valid[b]) >= 25:
                hi, lo = (a, b) if valid[a] > valid[b] else (b, a)
                disagreements.append(
                    f"{LENS_NAMES[hi]} ({valid[hi]:.0f}) is far more positive than {LENS_NAMES[lo]} ({valid[lo]:.0f}). "
                    f"{LENS_NAMES[hi]}: {_first_sentence(lenses[hi]['conclusion'])} "
                    f"{LENS_NAMES[lo]}: {_first_sentence(lenses[lo]['conclusion'])}")

    completeness = (ds.get("quality") or {}).get("completeness", 0)
    ev = sent.get("evidence_strength")
    spread = (max(valid.values()) - min(valid.values())) if len(valid) > 1 else 0
    conf_pts = (2 if completeness > 0.9 else 1 if completeness > 0.7 else 0) + (1 if ev == "strong" else 0) + \
               (1 if spread < 25 else 0) + (1 if ok(val.get("margin_of_safety")) else 0)
    confidence = "high" if conf_pts >= 4 else "medium" if conf_pts >= 2 else "low"

    unresolved = []
    for w in risk.get("hard_warnings", []):
        unresolved.append(f"Resolve hard warning: {w}")
    for r in risk.get("risks", [])[:4]:
        if r["severity"] == "high":
            unresolved.append(f"Verify '{r['risk']}' - {r['evidence']}")
    for k, lens in lenses.items():
        for lim in lens.get("limitations", [])[:1]:
            unresolved.append(f"{LENS_NAMES[k]}: {lim}")
    if (ds.get("quality") or {}).get("warnings"):
        unresolved.append("Data warning: " + "; ".join(str(w) for w in ds["quality"]["warnings"][:2])[:300])

    overall = factor_scores.get("overall")
    mos = val.get("margin_of_safety")
    val_view = ("valuation looks undemanding" if ok(mos) and mos > 0.15 else
                "valuation looks stretched" if ok(mos) and mos < -0.2 else
                "valuation looks roughly fair" if ok(mos) else "valuation vs market could not be assessed")
    base = fc["scenarios"]["base"]["cagr_5y"]
    priority = ("high" if ok(overall) and overall >= 65 and not risk.get("hard_warnings") else
                "medium" if ok(overall) and overall >= 50 else "low")
    summary = (f"{ds['name']}: business quality {bq.get('rating')}, management {mq.get('rating')}; base case sales "
               f"{pct(base['sales'])}%/yr and EPS {pct(base['eps'])}%/yr over 5 years; {val_view}"
               f"{f' (margin of safety {pct(mos, 0)}%)' if ok(mos) else ''}. Sentiment {sent.get('label')}. "
               f"Research priority: {priority}.")

    out = {
        "summary": summary,
        "research_priority": priority,
        "overall_score": overall,
        "lens_scores": scores,
        "disagreements": disagreements,
        "confidence": confidence,
        "unresolved_questions": unresolved[:10],
        "caveat": ("Scores prioritise research; they are not predictions or recommendations. "
                   "Philosophy names denote analytical frameworks, not the investors' own views."),
        "narrative": None,
        "narrative_source": "deterministic",
    }
    if use_llm:
        res = write_narrative(ds, diag, fc, val, rel, lenses, bq, mq, risk, sent)
        if res:
            out["narrative"] = res
            out["narrative_source"] = "llm"
    return out

"""Sentiment analyst: finance-specific lexicon scoring, event classification and momentum.

Deterministic and explainable: every scored item keeps the matched terms. Sources are weighted by
evidence class (exchange filings > publisher news > community posts).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from ..util import ok

POSITIVE = {
    "beat": 2, "beats": 2, "record": 2, "surge": 2, "surges": 2, "jumps": 2, "soars": 2, "rally": 1,
    "upgrade": 2, "upgraded": 2, "outperform": 2, "buy": 1, "order": 1, "orders": 1, "wins": 2, "win": 1,
    "bags": 2, "secures": 2, "contract": 1, "expansion": 1, "expands": 1, "capacity": 1, "launch": 1,
    "launches": 1, "growth": 1, "grows": 1, "rises": 1, "rise": 1, "higher": 1, "strong": 1, "robust": 2,
    "profit": 1, "margin expansion": 2, "approval": 2, "approved": 1, "dividend": 1, "buyback": 2,
    "acquisition": 1, "partnership": 1, "deleveraging": 2, "debt-free": 2, "raises guidance": 3,
    "guidance raised": 3, "all-time high": 1, "accumulate": 1, "healthy": 1, "improves": 1, "improved": 1,
}
NEGATIVE = {
    "miss": 2, "misses": 2, "falls": 1, "fall": 1, "decline": 1, "declines": 1, "plunge": 2, "plunges": 2,
    "slump": 2, "crash": 3, "downgrade": 2, "downgraded": 2, "sell": 1, "underperform": 2, "loss": 1,
    "losses": 1, "weak": 1, "pressure": 1, "slowdown": 2, "delay": 1, "delayed": 1, "probe": 2,
    "investigation": 2, "penalty": 2, "fine": 1, "fraud": 3, "default": 3, "resigns": 2, "resignation": 2,
    "auditor resign": 4, "pledge": 2, "pledged": 2, "raid": 3, "show cause": 2, "sebi order": 3,
    "litigation": 1, "lawsuit": 2, "recall": 2, "warning letter": 3, "import alert": 3, "strike": 1,
    "cuts guidance": 3, "guidance cut": 3, "layoffs": 1, "write-off": 2, "impairment": 2, "qualified opinion": 4,
    "insolvency": 4, "nclt": 3, "cancelled": 2, "cancellation": 2, "headwinds": 1, "lower": 1,
}

EVENT_RULES = [
    ("results", r"\b(results?|q[1-4]|quarter|earnings|financial results)\b"),
    ("order_win", r"\b(order|contract|bags|secures|wins|awarded|loa)\b"),
    ("capacity_capex", r"\b(capacity|capex|plant|commission|expansion|greenfield|brownfield)\b"),
    ("corporate_action", r"\b(dividend|bonus|split|buyback|rights issue|record date)\b"),
    ("fundraise", r"\b(qip|preferential|fund ?rais|ncd|debentures|allotment)\b"),
    ("m_and_a", r"\b(acqui|merger|amalgamation|stake|joint venture|jv)\b"),
    ("management_change", r"\b(resign|appoint|ceo|cfo|managing director|kmp|cessation)\b"),
    ("regulatory_legal", r"\b(sebi|penalty|show cause|litigation|court|nclt|tax demand|gst|usfda|warning letter|probe|raid)\b"),
    ("rating", r"\b(credit rating|rating|crisil|icra|care ratings|upgrade|downgrade)\b"),
    ("investor_meet", r"\b(analyst|investor meet|conference call|earnings call|con-call|concall)\b"),
    ("governance", r"\b(auditor|pledge|related party|insider|whistle)\b"),
]

SOURCE_WEIGHT = {"announcement": 1.0, "filing": 1.0, "news": 0.8, "community": 0.5, "user": 0.6}


def score_text(text: str) -> tuple[float, list[str]]:
    t = f" {text.lower()} "
    s, hits = 0.0, []
    for term, w in POSITIVE.items():
        if re.search(r"\b" + re.escape(term) + r"\b", t):
            s += w
            hits.append(f"+{term}")
    for term, w in NEGATIVE.items():
        if re.search(r"\b" + re.escape(term) + r"\b", t):
            s -= w
            hits.append(f"-{term}")
    # squash to -1..1
    return max(-1.0, min(1.0, s / 4.0)), hits


def classify_event(text: str) -> str:
    t = text.lower()
    for name, pattern in EVENT_RULES:
        if re.search(pattern, t):
            return name
    return "other"


def _recency_weight(d: str | None) -> float:
    if not d:
        return 0.5
    try:
        age = (datetime.now(timezone.utc).date() - date.fromisoformat(d[:10])).days
    except ValueError:
        return 0.5
    return max(0.15, 1.0 - age / 365.0)


def analyze(ds: dict, user_notes: list[dict] | None = None) -> dict:
    items = []
    for ev in ds.get("events", []):
        text = f"{ev.get('title', '')}. {ev.get('summary', '')}"
        s, hits = score_text(text)
        kind = ev.get("kind", "news")
        items.append({**ev, "sentiment": round(s, 2), "terms": hits, "event_type": classify_event(text),
                      "weight": SOURCE_WEIGHT.get(kind, 0.7) * _recency_weight(ev.get("date"))})
    vp = (ds.get("third_party") or {}).get("valuepickr") or {}
    for p in vp.get("recent_posts", [])[:20]:
        s, hits = score_text(p["text"][:1500])
        items.append({"title": p["text"][:140] + ("..." if len(p["text"]) > 140 else ""), "date": (p.get("created_at") or "")[:10],
                      "url": p.get("url"), "source": "ValuePickr", "kind": "community", "sentiment": round(s, 2),
                      "terms": hits, "event_type": classify_event(p["text"][:600]),
                      "weight": SOURCE_WEIGHT["community"] * _recency_weight(p.get("created_at")) * (1 + min(p.get("likes", 0), 20) / 20)})
    for n in user_notes or []:
        s, hits = score_text(n.get("text", ""))
        items.append({"title": n.get("text", "")[:140], "date": (n.get("created_at") or "")[:10], "source": "Your note",
                      "kind": "user", "sentiment": round(s, 2), "terms": hits, "event_type": classify_event(n.get("text", "")),
                      "weight": SOURCE_WEIGHT["user"], "label": "user opinion"})

    num = sum(i["sentiment"] * i["weight"] for i in items)
    den = sum(i["weight"] for i in items)
    text_score = num / den if den else 0.0

    st = (ds.get("market") or {}).get("stats") or {}
    momentum = 0.0
    parts = []
    if ok(st.get("return_6m")):
        momentum += max(-1, min(1, st["return_6m"] / 0.3)) * 0.4
        parts.append(f"6m return {st['return_6m']:.0%}")
    if ok(st.get("return_1y")):
        momentum += max(-1, min(1, st["return_1y"] / 0.4)) * 0.3
    if st.get("above_dma200") is not None:
        momentum += 0.3 if st["above_dma200"] else -0.3
        parts.append("above 200-DMA" if st["above_dma200"] else "below 200-DMA")

    sh = ds.get("shareholding", {})
    inst = 0.0
    for key in ("fiis", "diis"):
        s = [x for x in sh.get(key, []) if ok(x)]
        if len(s) >= 5:
            inst += (s[-1] - s[-5]) / 5.0  # % points over ~4 quarters
    inst = max(-1.0, min(1.0, inst))

    combined = 0.5 * text_score + 0.3 * momentum + 0.2 * inst
    counts = {}
    for i in items:
        counts[i["event_type"]] = counts.get(i["event_type"], 0) + 1
    label = "positive" if combined > 0.15 else "negative" if combined < -0.15 else "neutral"
    evidence_strength = "strong" if den > 6 else "moderate" if den > 2 else "weak"
    return {
        "score": round(combined * 100, 1),  # -100..100
        "label": label,
        "components": {"text": round(text_score * 100, 1), "price_momentum": round(momentum * 100, 1),
                       "institutional_flow": round(inst * 100, 1)},
        "momentum_notes": parts,
        "event_counts": counts,
        "evidence_strength": evidence_strength,
        "items": sorted(items, key=lambda x: x.get("date") or "", reverse=True)[:60],
    }

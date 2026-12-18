"""Personal research workspace: notes, message interpretation, assumption sets, uploads, chat.

User input is always labelled (opinion / hypothesis / user-supplied data) and stored separately from
verified data. An assumption set is versioned; revising it never overwrites the baseline analysis.
"""
from __future__ import annotations

import re

from .agents import llm
from .config import settings
from .db import new_id, now_iso, store
from .rag import ingest as rag_ingest
from .rag import store as rag_store

# ------------------------------------------------------------------ message interpretation

PATTERNS = [
    ("revenue_growth", r"(?:revenue|sales|top[- ]?line)\s+(?:growth|grow(?:s|ing)?|cagr)[^0-9\-]{0,25}(-?\d+(?:\.\d+)?)\s*%"),
    ("revenue_growth", r"(?:grow|growth of|cagr of)\s+(-?\d+(?:\.\d+)?)\s*%\s+(?:in\s+)?(?:revenue|sales)"),
    ("ebitda_margin", r"(?:ebitda|operating)\s+margins?[^0-9\-]{0,25}(-?\d+(?:\.\d+)?)\s*%"),
    ("tax_rate", r"tax\s+rate[^0-9]{0,15}(\d+(?:\.\d+)?)\s*%"),
    ("capex_pct_sales", r"capex[^0-9]{0,25}(\d+(?:\.\d+)?)\s*%\s+of\s+(?:revenue|sales)"),
    ("wacc", r"(?:wacc|discount rate|cost of capital)[^0-9]{0,15}(\d+(?:\.\d+)?)\s*%"),
    ("terminal_growth", r"terminal\s+growth[^0-9]{0,15}(\d+(?:\.\d+)?)\s*%"),
    ("capacity_increase", r"(?:capacity|volumes?)[^.]{0,40}?(?:by|of|\+)\s*(\d+(?:\.\d+)?)\s*%"),
    ("capacity_increase", r"(?:add|adds|adding|increase|increases|expand|expands|raise)\w*\s+(\d+(?:\.\d+)?)\s*%\s+(?:more\s+|additional\s+)?(?:capacity|volumes?)"),
    ("order_book", r"order\s*book[^0-9]{0,25}(?:rs\.?|inr|₹|\$)?\s*([\d,]+(?:\.\d+)?)\s*(?:cr|crore|mn|million|bn|billion)?"),
]
HYPOTHESIS_CUES = r"\b(may|might|could|expect|believe|think|guid|target|plan|likely|estimate|assume)\w*"


def interpret(text: str) -> dict:
    t = (text or "").lower()
    found = []
    for key, pat in PATTERNS:
        for m in re.finditer(pat, t):
            raw = m.group(1).replace(",", "")
            try:
                val = float(raw)
            except ValueError:
                continue
            value = val / 100 if key not in ("order_book",) else val
            span = text[max(0, m.start() - 40): m.end() + 40].strip()
            found.append({"assumption": key, "value": value, "context": span})
    kind = "hypothesis" if re.search(HYPOTHESIS_CUES, t) else "observation"
    from .sentiment.analyzer import classify_event, score_text

    s, terms = score_text(text)
    suggested = {}
    for f in found:
        if f["assumption"] in ("revenue_growth", "ebitda_margin", "tax_rate", "capex_pct_sales", "wacc", "terminal_growth"):
            suggested.setdefault(f["assumption"], f["value"])
    years = re.search(r"over\s+(?:the\s+next\s+)?(\d+|three|two|four|five)\s+years", t)
    if "capacity_increase" in {f["assumption"] for f in found} and "revenue_growth" not in suggested:
        cap = next(f["value"] for f in found if f["assumption"] == "capacity_increase")
        n = {"two": 2, "three": 3, "four": 4, "five": 5}.get(years.group(1), None) if years else None
        n = n or (int(years.group(1)) if years and years.group(1).isdigit() else 3)
        suggested["capacity_driven_extra_growth"] = round((1 + cap) ** (1 / n) - 1, 4)
    return {
        "label": f"user {kind}",
        "extracted": found,
        "suggested_overrides": suggested,
        "sentiment": round(s, 2),
        "sentiment_terms": terms,
        "event_type": classify_event(text),
        "status": "unverified",
        "note": "Extracted values are your hypotheses. Apply them as an assumption set to see a revised scenario; "
                "the baseline analysis is kept unchanged.",
    }


def verify_hypothesis(company_id: str, user_id: str, text: str) -> list[dict]:
    """Look for supporting/contradicting evidence in indexed documents (official & third-party)."""
    hits = rag_store.search(text, company_id=company_id, user_id=user_id, k=5)
    return [{"sid": h["sid"], "source": h["source"], "doc_type": h["doc_type"], "page": h.get("page"),
             "url": h.get("url"), "excerpt": h["text"][:400], "private": h["private"]} for h in hits]


# ------------------------------------------------------------------ notes

def add_note(user_id: str, company_id: str | None, text: str, tags: list[str] | None = None) -> dict:
    interp = interpret(text)
    doc = {"_id": new_id(), "kind": "note", "user_id": user_id, "company_id": company_id, "text": text,
           "tags": tags or [], "interpretation": interp, "created_at": now_iso()}
    if company_id:
        doc["evidence"] = verify_hypothesis(company_id, user_id, text) if text.strip() else []
    store["user_research"].insert_one(doc)
    rag_store.add_document(company_id=company_id, user_id=user_id, doc_id=doc["_id"], title="Note",
                           source="Your note", doc_type="user_note", source_class=4, pages=[(None, text)],
                           date=doc["created_at"][:10], label=interp["label"])
    return doc


def list_items(user_id: str, kind: str | None = None, company_id: str | None = None) -> list[dict]:
    flt = {"user_id": user_id}
    if kind:
        flt["kind"] = kind
    if company_id:
        flt["company_id"] = company_id
    return store["user_research"].find(flt, sort=("created_at", -1), limit=200)


def delete_item(user_id: str, item_id: str) -> bool:
    item = store["user_research"].find_one({"_id": item_id, "user_id": user_id})
    if not item:
        return False
    rag_store.remove_document(item_id)
    store["user_research"].delete_one({"_id": item_id, "user_id": user_id})
    return True


# ------------------------------------------------------------------ assumption sets (versioned)

ALLOWED_OVERRIDES = {"revenue_growth", "ebitda_margin", "tax_rate", "capex_pct_sales", "annual_dilution", "wacc",
                     "terminal_growth", "beta", "risk_free", "equity_risk_premium", "sales_to_capital", "terminal_roic", "price"}


def save_assumptions(user_id: str, company_id: str, name: str, overrides: dict, rationale: str = "",
                     evidence: list | None = None, parent_id: str | None = None) -> dict:
    clean = {}
    for k, v in (overrides or {}).items():
        if k not in ALLOWED_OVERRIDES or v in (None, ""):
            continue
        if isinstance(v, list):
            clean[k] = [float(x) for x in v if x not in (None, "")]
        else:
            clean[k] = float(v)
    version = 1
    if parent_id:
        parent = store["user_research"].find_one({"_id": parent_id, "user_id": user_id})
        version = (parent or {}).get("version", 0) + 1
    doc = {"_id": new_id(), "kind": "assumption_set", "user_id": user_id, "company_id": company_id, "name": name,
           "overrides": clean, "rationale": rationale, "evidence": evidence or [], "parent_id": parent_id,
           "version": version, "label": "user assumptions (unverified)", "approved_by_user": True,
           "created_at": now_iso()}
    store["user_research"].insert_one(doc)
    return doc


def get_assumptions(user_id: str, set_id: str) -> dict | None:
    return store["user_research"].find_one({"_id": set_id, "user_id": user_id, "kind": "assumption_set"})


# ------------------------------------------------------------------ uploads

def upload(user_id: str, company_id: str | None, filename: str, data: bytes, note: str = "") -> dict:
    ext = rag_ingest.validate(filename, data, settings.MAX_UPLOAD_MB)
    doc_id = new_id()
    path = settings.UPLOAD_DIR / f"{doc_id}{ext}"  # stored outside any web root, under an opaque name
    path.write_bytes(data)
    parsed = rag_ingest.parse(ext, data)
    n = rag_store.add_document(company_id=company_id, user_id=user_id, doc_id=doc_id, title=filename,
                               source=f"Upload: {filename}", doc_type="user_upload", source_class=4,
                               pages=parsed["pages"], label="user-supplied document")
    assumptions = rag_ingest.extract_assumptions(parsed.get("tables", []))
    doc = {"_id": doc_id, "kind": "upload", "user_id": user_id, "company_id": company_id, "filename": filename,
           "ext": ext, "size": len(data), "pages": len(parsed["pages"]), "chunks": n, "note": note,
           "detected_assumptions": assumptions, "ocr_needed": parsed.get("ocr_needed", False),
           "status": "indexed" if n else "no text extracted", "created_at": now_iso()}
    store["user_research"].insert_one(doc)
    store["documents"].insert_one({"_id": new_id(), "company_id": company_id, "user_id": user_id, "doc_id": doc_id,
                                   "title": filename, "doc_type": "user_upload", "source_class": 4,
                                   "extraction_status": doc["status"], "created_at": now_iso()})
    return doc


# ------------------------------------------------------------------ chat

CHAT_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "object", "properties": {
            "sid": {"type": "string"}, "supports": {"type": "string"}}, "required": ["sid", "supports"],
            "additionalProperties": False}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["answer", "citations", "confidence", "gaps"],
    "additionalProperties": False,
}


def chat(user_id: str, company_id: str | None, question: str, history: list[dict] | None = None,
         analysis_summary: str | None = None) -> dict:
    hits = rag_store.search(question, company_id=company_id, user_id=user_id, k=8)
    if not hits:
        return {"answer": "No indexed evidence found for this company yet. Run an analysis (which indexes public "
                          "evidence) or upload documents, then ask again.", "citations": [], "sources": [],
                "confidence": "low", "gaps": ["no evidence"], "mode": "none"}
    sources = [{"sid": h["sid"], "title": h["title"], "source": h["source"], "doc_type": h["doc_type"],
                "page": h.get("page"), "url": h.get("url"), "date": h.get("date"), "label": h.get("label"),
                "private": h["private"], "excerpt": h["text"][:500]} for h in hits]
    if llm.available():
        conv = "\n".join(f"{m['role']}: {m['content'][:800]}" for m in (history or [])[-6:])
        res = llm.structured(
            "Answer the user's research question using only the evidence provided. Cite evidence ids (S1, S2, ...) "
            "for every material claim. Label user notes/uploads as the user's own material. If evidence is "
            "insufficient, say what is missing.",
            (f"Analysis summary (computed by the app): {analysis_summary}\n\n" if analysis_summary else "") +
            (f"Conversation so far:\n{conv}\n\n" if conv else "") +
            f"Evidence:\n{llm.evidence_block(hits)}\n\nQuestion: {question}",
            CHAT_SCHEMA, max_tokens=8000)
        if res:
            return {**res, "sources": sources, "mode": "llm"}
    # deterministic extractive fallback
    bullets = []
    for h in hits[:4]:
        sent = re.split(r"(?<=[.!?])\s+", h["text"].strip())
        best = max(sent, key=lambda s: len(set(rag_store.tokenize(s)) & set(rag_store.tokenize(question))), default="")
        bullets.append(f"[{h['sid']}] {best[:300]}")
    return {"answer": "Most relevant evidence (extractive mode - configure ANTHROPIC_API_KEY for synthesised answers):\n"
                      + "\n".join(bullets),
            "citations": [{"sid": h["sid"], "supports": "retrieved"} for h in hits[:4]],
            "sources": sources, "confidence": "low", "gaps": ["LLM not configured"], "mode": "extractive"}

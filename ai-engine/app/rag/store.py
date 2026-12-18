"""Chunk storage and hybrid retrieval (vector + BM25 keyword + metadata filters, fused with RRF).

On MongoDB Atlas with ATLAS_VECTOR_INDEX set, the vector leg uses $vectorSearch; otherwise cosine
similarity is computed in-process over the (company/user filtered) candidate set.
Private chunks (user uploads/notes) are only visible to their owner.
"""
from __future__ import annotations

import math
from collections import Counter

import numpy as np

from ..config import settings
from ..db import new_id, now_iso, store
from .embed import get_embedder, tokenize


def chunk_text(text: str, size: int = 1100, overlap: int = 150) -> list[str]:
    text = (text or "").strip()
    if len(text) <= size:
        return [text] if text else []
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > size:  # very long paragraph
            head, p = p[:size], p[size - overlap:]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 1 > size and cur:
            chunks.append(cur)
            cur = cur[-overlap:] + " " + p
        else:
            cur = (cur + "\n" + p) if cur else p
    if cur:
        chunks.append(cur)
    return chunks


def add_document(*, company_id: str | None, user_id: str | None, doc_id: str, title: str, source: str,
                 doc_type: str, source_class: int, pages: list[tuple[int | None, str]], url: str | None = None,
                 date: str | None = None, label: str | None = None) -> int:
    emb = get_embedder()
    rows = []
    for page, text in pages:
        for ch in chunk_text(text):
            rows.append({"page": page, "text": ch})
    if not rows:
        return 0
    vecs = emb.embed([r["text"] for r in rows])
    batch = []
    for r, v in zip(rows, vecs):
        batch.append({
            "_id": new_id(), "company_id": company_id, "user_id": user_id, "doc_id": doc_id, "title": title,
            "source": source, "doc_type": doc_type, "source_class": source_class, "page": r["page"],
            "text": r["text"], "url": url, "date": date, "label": label,
            "embedding": [round(float(x), 5) for x in v], "embedder": emb.name, "created_at": now_iso(),
        })
    store["research_chunks"].insert_many(batch)
    return len(rows)


def remove_document(doc_id: str) -> int:
    return store["research_chunks"].delete_many({"doc_id": doc_id})


def _candidates(company_id: str | None, user_id: str | None) -> list[dict]:
    col = store["research_chunks"]
    flt = {"company_id": company_id} if company_id else {}
    docs = col.find(flt)
    # shared (scraped/public) chunks have user_id None; private ones only for their owner
    return [d for d in docs if d.get("user_id") in (None, user_id)]


def _bm25(query_toks: list[str], docs: list[dict], k1=1.4, b=0.75) -> list[float]:
    toks = [tokenize(d["text"]) for d in docs]
    N = len(docs)
    avgdl = sum(len(t) for t in toks) / N if N else 1
    df = Counter()
    for t in toks:
        df.update(set(t))
    scores = []
    for t in toks:
        tf = Counter(t)
        s = 0.0
        for q in query_toks:
            if q not in tf:
                continue
            idf = math.log(1 + (N - df[q] + 0.5) / (df[q] + 0.5))
            s += idf * tf[q] * (k1 + 1) / (tf[q] + k1 * (1 - b + b * len(t) / avgdl))
        scores.append(s)
    return scores


def search(query: str, *, company_id: str | None, user_id: str | None, k: int = 8,
           doc_types: list[str] | None = None) -> list[dict]:
    emb = get_embedder()
    qv = emb.embed([query])[0]
    cands = _candidates(company_id, user_id)
    if doc_types:
        cands = [c for c in cands if c.get("doc_type") in doc_types]
    cands = [c for c in cands if c.get("embedder") == emb.name] or cands
    if not cands:
        return []

    vec_rank: dict[str, int] = {}
    if store.backend == "mongodb" and settings.ATLAS_VECTOR_INDEX:
        try:
            pipeline = [{"$vectorSearch": {"index": settings.ATLAS_VECTOR_INDEX, "path": "embedding",
                                           "queryVector": qv.tolist(), "numCandidates": 200, "limit": 50,
                                           "filter": {"company_id": company_id} if company_id else {}}},
                        {"$project": {"_id": 1}}]
            ids = [d["_id"] for d in store.mongo_db["research_chunks"].aggregate(pipeline)]
            vec_rank = {i: n for n, i in enumerate(ids)}
        except Exception:  # noqa: BLE001
            vec_rank = {}
    if not vec_rank:
        M = np.array([c["embedding"] for c in cands if len(c.get("embedding", [])) == len(qv)], dtype=np.float32)
        valid = [c for c in cands if len(c.get("embedding", [])) == len(qv)]
        if len(valid):
            sims = M @ qv
            order = np.argsort(-sims)
            vec_rank = {valid[i]["_id"]: n for n, i in enumerate(order[:50])}
    kw = _bm25(tokenize(query), cands)
    kw_order = sorted(range(len(cands)), key=lambda i: -kw[i])
    kw_rank = {cands[i]["_id"]: n for n, i in enumerate(kw_order[:50]) if kw[i] > 0}

    fused = {}
    for cid, rnk in vec_rank.items():
        fused[cid] = fused.get(cid, 0) + 1 / (60 + rnk)
    for cid, rnk in kw_rank.items():
        fused[cid] = fused.get(cid, 0) + 1 / (60 + rnk)
    by_id = {c["_id"]: c for c in cands}
    top = sorted(fused.items(), key=lambda x: -x[1])[:k]
    out = []
    for n, (cid, sc) in enumerate(top, 1):
        c = by_id[cid]
        out.append({"sid": f"S{n}", "chunk_id": cid, "score": round(sc, 5), "text": c["text"], "title": c.get("title"),
                    "source": c.get("source"), "doc_type": c.get("doc_type"), "source_class": c.get("source_class"),
                    "page": c.get("page"), "url": c.get("url"), "date": c.get("date"), "label": c.get("label"),
                    "private": c.get("user_id") is not None})
    return out

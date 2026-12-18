"""Versioned internal API consumed by the Node.js gateway.

Authentication: the gateway authenticates users (JWT) and calls this service with a shared
X-Internal-Key plus X-User-Id. This service is not meant to be exposed publicly.
"""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import assistant, insights, jobs, pipeline, research
from ..agents import llm
from ..config import settings
from ..data_sources import identity as ident
from ..data_sources import market
from ..db import store
from ..ranking import dossier

router = APIRouter(prefix="/v1")


def auth(x_internal_key: str = Header(default=""), x_user_id: str = Header(default="")) -> str:
    if not hmac.compare_digest(x_internal_key.encode(), settings.INTERNAL_API_KEY.encode()):
        raise HTTPException(status_code=401, detail="invalid internal key")
    return x_user_id or "anonymous"


# ---------------------------------------------------------------- health / meta

@router.get("/health")
def health():
    from ..rag.embed import get_embedder

    return {"status": "ok", "store": store.backend, "jobs": jobs.backend(), "llm": llm.available(),
            "llm_model": llm.model_name() if llm.available() else None, "llm_provider": llm.provider(), "embedder": get_embedder().name,
            "model_version": settings.MODEL_VERSION}


# ---------------------------------------------------------------- stocks

@router.get("/stocks/search")
def search(q: str = Query(..., min_length=1, max_length=60), market: str = "ALL", user: str = Depends(auth)):
    return {"results": ident.search(q, market.upper())}


class ResolveReq(BaseModel):
    queries: list[str] = Field(..., min_length=1, max_length=2000)


@router.post("/stocks/resolve")
def resolve_bulk(body: ResolveReq, user: str = Depends(auth)):
    """Match a pasted/uploaded list (tickers, ISINs or company names) to listed companies before a ranking run."""
    return ident.resolve_many([q[:120] for q in body.queries])


class AnalyzeReq(BaseModel):
    query: str = Field(..., min_length=1, max_length=80)
    refresh: bool = False
    use_llm: bool = True
    ingest_documents: bool = True
    override_set_id: str | None = None
    weights: dict[str, float] | None = None


@router.post("/stocks/analyze")
def analyze(req: AnalyzeReq, user: str = Depends(auth)):
    overrides = None
    if req.override_set_id:
        s = research.get_assumptions(user, req.override_set_id)
        if not s:
            raise HTTPException(404, "assumption set not found")
        overrides = s["overrides"]
    if not ident.resolve(req.query):
        raise HTTPException(404, f"Unknown company '{req.query}'")
    job = jobs.submit("analyze", {**req.model_dump(), "overrides": overrides, "user_id": user}, user)
    return {"job_id": job["_id"], "status": job["status"], "backend": job["backend"]}


class BulkReq(BaseModel):
    tickers: list[str] = Field(..., min_length=1, max_length=1000)
    weights: dict[str, float] | None = None
    top_n: int = Field(5, ge=1, le=50)
    refresh: bool = False


@router.post("/stocks/bulk-analyze")
@router.post("/rankings/generate")
def rank(req: BulkReq, user: str = Depends(auth)):
    job = jobs.submit("rank", {**req.model_dump(), "user_id": user}, user)
    return {"job_id": job["_id"], "status": job["status"], "backend": job["backend"]}


class CallsReq(BaseModel):
    tickers: list[str] = Field(..., min_length=1, max_length=1000)
    use_llm: bool = False
    refresh: bool = False


@router.post("/calls/generate")
def calls_generate(req: CallsReq, user: str = Depends(auth)):
    """Earnings-call commentary + said-vs-did for every stock in a list (runs as a job)."""
    job = jobs.submit("calls", {**req.model_dump(), "user_id": user}, user)
    return {"job_id": job["_id"], "status": job["status"], "backend": job["backend"]}


@router.get("/calls")
def calls_list(user: str = Depends(auth)):
    docs = store["call_reports"].find({"user_id": user}, sort=("created_at", -1), limit=20)
    return {"reports": [{"_id": d["_id"], "created_at": d["created_at"], "stats": d.get("stats"),
                         "names": [r["name"] for r in d.get("items", [])[:6]]} for d in docs]}


@router.get("/calls/{rid}")
def calls_get(rid: str, user: str = Depends(auth)):
    doc = store["call_reports"].find_one({"_id": rid})
    if not doc or doc.get("user_id") not in (None, user):
        raise HTTPException(404, "report not found")
    return doc


@router.get("/rankings")
def rankings(user: str = Depends(auth)):
    docs = store["rankings"].find({"user_id": user}, sort=("created_at", -1), limit=20)
    return {"rankings": [{"_id": d["_id"], "created_at": d["created_at"], "universe": d["universe"],
                          "picks": d["shortlist"]["picks"]} for d in docs]}


@router.get("/rankings/{rid}")
def ranking(rid: str, user: str = Depends(auth)):
    doc = store["rankings"].find_one({"_id": rid})
    if not doc or doc.get("user_id") not in (None, user):
        raise HTTPException(404, "ranking not found")
    return doc


@router.get("/rankings/{rid}/dossiers")
def ranking_dossiers(rid: str, scope: str = "picks", user: str = Depends(auth)):
    """Detailed per-company dossiers for a ranking's picks (scope=picks) or every ranked company (scope=all)."""
    doc = ranking(rid, user)
    sl = doc["shortlist"]
    rows = {r["company_id"]: r for r in sl["ranked"]}
    ids = list(sl["picks"]) if scope == "picks" else [r["company_id"] for r in sl["ranked"]]
    out, missing = [], []
    for cid in ids:
        rid_ = (rows.get(cid) or {}).get("run_id")
        run = pipeline.current(store["analysis_runs"].find_one({"_id": rid_})) if rid_ else None
        run = run or pipeline.latest_run(cid, user)
        if not run:
            missing.append(cid)
            continue
        d = dossier.build(run)
        row = rows.get(cid) or {}
        d["ranking"] = {"rank": row.get("rank"), "selected": row.get("selected"), "risk_adjusted": row.get("risk_adjusted"),
                        "expected_return_3y": row.get("expected_return_3y"), "bear_downside": row.get("bear_downside"),
                        "weight": (doc.get("portfolio") or {}).get("weights", {}).get(cid),
                        "reasons": sl.get("reasons", {}).get(cid, [])}
        out.append(d)
    return {"ranking_id": rid, "scope": scope, "dossiers": out, "missing": missing}


@router.get("/analysis/{run_id}/dossier")
def analysis_dossier(run_id: str, user: str = Depends(auth)):
    return dossier.build(analysis(run_id, user))


def _run_for(cid: str, user: str) -> dict:
    identity = ident.resolve(cid)
    if not identity:
        raise HTTPException(404, "unknown company")
    run = pipeline.latest_run(identity.company_id, user)
    if not run:
        raise HTTPException(404, "no analysis yet - start one with POST /stocks/analyze")
    return run


@router.get("/stocks/{cid}/report")
def report(cid: str, user: str = Depends(auth)):
    run = _run_for(cid, user)
    return {**run, "commentary_stale": pipeline.commentary_stale(run)}


class CommentaryReq(BaseModel):
    run_id: str | None = Field(default=None, max_length=40)
    force: bool = False


@router.post("/stocks/{cid}/commentary")
def commentary_refresh(cid: str, req: CommentaryReq, user: str = Depends(auth)):
    """Bring the earnings-call sections of a saved analysis up to date, so the page never needs a full Refresh."""
    if req.run_id:
        run = store["analysis_runs"].find_one({"_id": req.run_id})
        if not run or run.get("user_id") not in (None, user):
            raise HTTPException(404, "analysis not found")
    else:
        run = _run_for(cid, user)
    if not req.force and not pipeline.commentary_stale(run):
        return {"run_id": run["_id"], "commentary": run["commentary"], "management_quality": run.get("management_quality"),
                "updated": False}
    fields = pipeline.refresh_commentary(run)
    return {"run_id": run["_id"], **fields, "updated": True}


@router.get("/stocks/{cid}/quote")
def stock_quote(cid: str, user: str = Depends(auth)):
    """Latest traded price (shared for 45 s)."""
    identity = ident.resolve(cid)
    if not identity:
        raise HTTPException(404, "unknown company")
    try:
        return {"company_id": identity.company_id, **market.quote(identity.country, identity.ticker)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"latest price unavailable: {str(exc)[:120]}") from exc


class NarrativeReq(BaseModel):
    run_id: str = Field(max_length=40)


@router.post("/stocks/{cid}/narrative")
def narrative(cid: str, req: NarrativeReq, user: str = Depends(auth)):
    """Add the AI narrative to a saved analysis that was made without one."""
    run = store["analysis_runs"].find_one({"_id": req.run_id})
    if not run or run.get("user_id") not in (None, user):
        raise HTTPException(404, "analysis not found")
    return {"run_id": run["_id"], "committee": pipeline.ensure_narrative(run)}


@router.get("/stocks/{cid}/financials")
def financials(cid: str, user: str = Depends(auth)):
    run = _run_for(cid, user)
    ds = run["dataset"]
    return {"company_id": run["company_id"], "currency": ds["currency"], "unit": ds["unit"], "basis": ds["basis"],
            "accounting": ds["accounting"], "fy_labels": ds["fy_labels"], "annual": ds["annual"],
            "quarterly": ds["quarterly"], "diagnostics": run["financials"], "quality": ds["quality"],
            "provenance": ds["provenance"]}


@router.get("/stocks/{cid}/forecast")
def forecast(cid: str, user: str = Depends(auth)):
    run = _run_for(cid, user)
    return {"company_id": run["company_id"], "run_id": run["_id"], "forecast": run["forecast"]}


@router.get("/stocks/{cid}/valuation")
def valuation(cid: str, user: str = Depends(auth)):
    run = _run_for(cid, user)
    return {"company_id": run["company_id"], "run_id": run["_id"], "valuation": run["valuation"], "multiples": run["multiples"]}


@router.get("/stocks/{cid}/peers")
def peers_and_policy(cid: str, refresh: bool = False, user: str = Depends(auth)):
    """Peer comparison plus government policy tailwinds and headwinds (fetched on demand, cached 12 h)."""
    return insights.section("peers", _run_for(cid, user), user, refresh)


@router.get("/stocks/{cid}/activity")
def news_and_trading(cid: str, refresh: bool = False, user: str = Depends(auth)):
    """News against the price, bulk/block deals, insider trades and delivery volumes (cached 2 h)."""
    return insights.section("activity", _run_for(cid, user), user, refresh)


@router.get("/stocks/{cid}/risks")
def risks(cid: str, user: str = Depends(auth)):
    run = _run_for(cid, user)
    return {"company_id": run["company_id"], "run_id": run["_id"], "risk": run["risk"]}


@router.get("/stocks/{cid}/management")
def management(cid: str, user: str = Depends(auth)):
    run = _run_for(cid, user)
    return {"company_id": run["company_id"], "run_id": run["_id"], "management_quality": run["management_quality"],
            "business_quality": run["business_quality"]}


@router.get("/stocks/{cid}/history")
def history(cid: str, user: str = Depends(auth)):
    identity = ident.resolve(cid)
    if not identity:
        raise HTTPException(404, "unknown company")
    runs = store["analysis_runs"].find({"company_id": identity.company_id}, sort=("created_at", -1), limit=30)
    return {"runs": [{"_id": r["_id"], "created_at": r["created_at"], "scenario_type": r["scenario_type"],
                      "overall": r["factor_scores"]["overall"], "value": r["valuation"].get("intrinsic_value_per_share"),
                      "override_set_id": r.get("override_set_id")} for r in runs if r.get("user_id") in (None, user)]}


@router.get("/analysis/{run_id}")
def analysis(run_id: str, user: str = Depends(auth)):
    run = store["analysis_runs"].find_one({"_id": run_id})
    if not run or run.get("user_id") not in (None, user):
        raise HTTPException(404, "analysis not found")
    run = pipeline.current(run)
    return {**run, "commentary_stale": pipeline.commentary_stale(run)}


@router.get("/analyses")
def analyses(user: str = Depends(auth), limit: int = 30):
    runs = store["analysis_runs"].find({"user_id": user}, sort=("created_at", -1), limit=limit)
    seen, out = set(), []
    for r in runs:
        if r["company_id"] in seen or r["scenario_type"] != "baseline":
            continue
        seen.add(r["company_id"])
        out.append({"_id": r["_id"], "company_id": r["company_id"], "name": r["name"], "created_at": r["created_at"],
                    "overall": r["factor_scores"]["overall"], "priority": r["committee"]["research_priority"],
                    "margin_of_safety": r["valuation"].get("margin_of_safety"), "sector": r["dataset"].get("sector")})
    return {"analyses": out}


@router.post("/jobs/{job_id}/stop")
def stop_job(job_id: str, user: str = Depends(auth)):
    if not jobs.request_stop(job_id, user):
        raise HTTPException(409, "job is not running")
    return {"job_id": job_id, "status": "stopping"}


@router.get("/jobs/{job_id}")
def job(job_id: str, user: str = Depends(auth)):
    j = jobs.get(job_id, user)
    if not j:
        raise HTTPException(404, "job not found")
    return j


# ---------------------------------------------------------------- research workspace

class NoteReq(BaseModel):
    company_id: str | None = None
    text: str = Field(..., min_length=1, max_length=20000)
    tags: list[str] = []


@router.post("/research/notes")
def add_note(req: NoteReq, user: str = Depends(auth)):
    cid = None
    if req.company_id:
        i = ident.resolve(req.company_id)
        cid = i.company_id if i else None
    return research.add_note(user, cid, req.text, req.tags)


class InterpretReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    company_id: str | None = None


@router.post("/research/interpret")
def interpret(req: InterpretReq, user: str = Depends(auth)):
    out = research.interpret(req.text)
    if req.company_id:
        i = ident.resolve(req.company_id)
        if i:
            out["evidence"] = research.verify_hypothesis(i.company_id, user, req.text)
    return out


@router.get("/research/items")
def items(kind: str | None = None, company_id: str | None = None, user: str = Depends(auth)):
    cid = None
    if company_id:
        i = ident.resolve(company_id)
        cid = i.company_id if i else company_id
    return {"items": research.list_items(user, kind, cid)}


@router.delete("/research/items/{item_id}")
def delete_item(item_id: str, user: str = Depends(auth)):
    if not research.delete_item(user, item_id):
        raise HTTPException(404, "not found")
    return {"deleted": item_id}


class AssumptionReq(BaseModel):
    company_id: str
    name: str = Field("My assumptions", max_length=120)
    overrides: dict[str, Any]
    rationale: str = Field("", max_length=5000)
    evidence: list[dict] = []
    parent_id: str | None = None


@router.post("/research/assumptions")
def assumptions(req: AssumptionReq, user: str = Depends(auth)):
    i = ident.resolve(req.company_id)
    if not i:
        raise HTTPException(404, "unknown company")
    return research.save_assumptions(user, i.company_id, req.name, req.overrides, req.rationale, req.evidence, req.parent_id)


class CompareReq(BaseModel):
    company_id: str
    override_set_id: str | None = None
    overrides: dict[str, Any] | None = None


@router.post("/research/compare")
def compare(req: CompareReq, user: str = Depends(auth)):
    ov = req.overrides or {}
    if req.override_set_id:
        s = research.get_assumptions(user, req.override_set_id)
        if not s:
            raise HTTPException(404, "assumption set not found")
        ov = s["overrides"]
    if not ov:
        raise HTTPException(400, "no overrides supplied")
    job = jobs.submit("compare", {"company": req.company_id, "overrides": ov, "override_set_id": req.override_set_id,
                                  "user_id": user}, user)
    return {"job_id": job["_id"], "status": job["status"]}


@router.post("/research/upload")
async def upload(file: UploadFile = File(...), company_id: str = Form(""), note: str = Form(""), user: str = Depends(auth)):
    data = await file.read()
    cid = None
    if company_id:
        i = ident.resolve(company_id)
        cid = i.company_id if i else None
    try:
        return research.upload(user, cid, file.filename or "upload", data, note)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ChatReq(BaseModel):
    company_id: str | None = None
    question: str = Field(..., min_length=2, max_length=4000)
    history: list[dict] = []


@router.post("/research/chat")
def chat(req: ChatReq, user: str = Depends(auth)):
    cid, summary = None, None
    if req.company_id:
        i = ident.resolve(req.company_id)
        cid = i.company_id if i else None
        run = pipeline.latest_run(cid, user) if cid else None
        if run:
            summary = run["committee"]["summary"]
    return research.chat(user, cid, req.question, req.history, summary)


# ---------------------------------------------------------------- "Ask Claude" assistant

class AssistantReq(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    conversation_id: str | None = Field(default=None, max_length=40)
    context: dict[str, Any] | None = None


@router.get("/assistant/status")
def assistant_status(user: str = Depends(auth)):
    return assistant.status()


@router.post("/assistant/chat")
def assistant_chat(req: AssistantReq, user: str = Depends(auth)):
    ctx = {k: str(v)[:80] for k, v in (req.context or {}).items() if k in ("company_id", "company_name", "ranking_id", "page") and v}
    return StreamingResponse(assistant.stream_chat(user, req.message, req.conversation_id, ctx), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/assistant/conversations")
def assistant_conversations(user: str = Depends(auth)):
    return {"conversations": assistant.conversations(user)}


@router.get("/assistant/conversations/{cid}")
def assistant_conversation(cid: str, user: str = Depends(auth)):
    conv = assistant.conversation(cid, user)
    if not conv:
        raise HTTPException(404, "conversation not found")
    return conv


@router.delete("/assistant/conversations/{cid}")
def assistant_delete(cid: str, user: str = Depends(auth)):
    if not assistant.delete_conversation(cid, user):
        raise HTTPException(404, "conversation not found")
    return {"deleted": cid}

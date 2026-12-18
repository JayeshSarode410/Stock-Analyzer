"""Asynchronous jobs with progress.

If REDIS_URL is set and reachable (and MongoDB is the store), jobs are sent to Celery workers
(see workers/). Otherwise a bounded in-process thread pool runs them. Job state lives in the
`jobs` collection either way, so the API reads status the same way.
"""
from __future__ import annotations

import logging
import traceback
from concurrent.futures import ThreadPoolExecutor

from .config import settings
from .db import flush_all, new_id, now_iso, store

log = logging.getLogger("jobs")
_pool = ThreadPoolExecutor(max_workers=settings.JOB_WORKERS, thread_name_prefix="job")
_celery = None


def _celery_app():
    global _celery
    if _celery is not None:
        return _celery or None
    _celery = False
    if settings.REDIS_URL and store.backend == "mongodb":
        try:
            import redis

            redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1).ping()
            from workers.celery_app import app as celery_app  # type: ignore

            _celery = celery_app
        except Exception as exc:  # noqa: BLE001
            log.warning("Celery/Redis unavailable (%s); using in-process jobs", exc.__class__.__name__)
    return _celery or None


def backend() -> str:
    return "celery" if _celery_app() else "in-process"


def update(job_id: str, **fields) -> None:
    fields["updated_at"] = now_iso()
    store["jobs"].update_one({"_id": job_id}, fields)


def progress_cb(job_id: str):
    def cb(pct: int, message: str = ""):
        fields = {"progress": int(pct), "message": message}
        if not stop_requested(job_id):
            fields["status"] = "running"
        update(job_id, **fields)
    return cb


def stop_requested(job_id: str) -> bool:
    job = store["jobs"].find_one({"_id": job_id})
    return bool(job and job.get("stop_requested"))


def request_stop(job_id: str, user_id: str | None) -> bool:
    """Ask a running job to finish early (rankings then complete with the companies processed so far)."""
    job = get(job_id, user_id)
    if not job or job.get("status") not in ("queued", "running", "stopping"):
        return False
    update(job_id, stop_requested=True, status="stopping", message="Stopping - finishing the companies already in progress")
    return True


def execute(job_id: str, kind: str, payload: dict) -> None:
    """Runs a job body (called in a thread or by a Celery worker)."""
    from . import pipeline

    update(job_id, status="running", started_at=now_iso())
    try:
        cb = progress_cb(job_id)
        if kind == "analyze":
            run = pipeline.analyze(payload["query"], user_id=payload.get("user_id"), overrides=payload.get("overrides"),
                                   override_set_id=payload.get("override_set_id"), refresh=payload.get("refresh", False),
                                   use_llm=payload.get("use_llm", True), ingest_documents=payload.get("ingest_documents", True),
                                   weights=payload.get("weights"), progress=cb)
            result = {"run_id": run["_id"], "company_id": run["company_id"], "name": run["name"]}
        elif kind == "rank":
            doc = pipeline.rank_universe(payload["tickers"], user_id=payload.get("user_id"), weights=payload.get("weights"),
                                         top_n=payload.get("top_n", 5), refresh=payload.get("refresh", False), progress=cb,
                                         should_stop=lambda: stop_requested(job_id))
            result = {"ranking_id": doc["_id"]}
        elif kind == "calls":
            doc = pipeline.calls_report(payload["tickers"], user_id=payload.get("user_id"), use_llm=payload.get("use_llm", False),
                                        refresh=payload.get("refresh", False), progress=cb,
                                        should_stop=lambda: stop_requested(job_id))
            result = {"report_id": doc["_id"]}
        elif kind == "compare":
            result = pipeline.compare(payload["company"], payload["user_id"], payload["overrides"],
                                      payload.get("override_set_id"), progress=cb)
        else:
            raise ValueError(f"unknown job kind {kind}")
        update(job_id, status="done", progress=100, message="Done", result=result, finished_at=now_iso())
    except Exception as exc:  # noqa: BLE001
        log.error("job %s failed: %s", job_id, traceback.format_exc())
        update(job_id, status="error", error=str(exc)[:500], finished_at=now_iso())
    finally:
        flush_all()  # make the results durable now rather than at the next background write


def submit(kind: str, payload: dict, user_id: str | None) -> dict:
    job_id = new_id()
    doc = {"_id": job_id, "kind": kind, "user_id": user_id, "status": "queued", "progress": 0, "message": "Queued",
           "created_at": now_iso(), "payload": {k: v for k, v in payload.items() if k != "user_id"}}
    store["jobs"].insert_one(doc)
    app = _celery_app()
    if app:
        app.send_task("workers.run_job", args=[job_id, kind, payload])
        doc["backend"] = "celery"
    else:
        _pool.submit(execute, job_id, kind, payload)
        doc["backend"] = "in-process"
    return doc


def get(job_id: str, user_id: str | None) -> dict | None:
    job = store["jobs"].find_one({"_id": job_id})
    if not job or (job.get("user_id") and user_id and job["user_id"] != user_id):
        return None
    return job

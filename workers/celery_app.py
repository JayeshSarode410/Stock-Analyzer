"""Celery application for background jobs (bulk ranking, analyses, document processing).

Used automatically by the intelligence service when REDIS_URL is set and reachable and MongoDB is
the store (job state is shared through MongoDB). Start a worker from the repo root:

    celery -A workers.celery_app worker --loglevel=info --concurrency=2

PYTHONPATH must include `ai-engine` so `app.*` imports resolve (docker-compose sets this).
"""
import os
import sys

from celery import Celery

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai-engine"))

app = Celery("equity_intelligence", broker=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
             backend=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, task_track_started=True,
                broker_connection_retry_on_startup=True)


@app.task(name="workers.run_job", bind=True, max_retries=0)
def run_job(self, job_id: str, kind: str, payload: dict):
    from app import jobs  # noqa: WPS433 - import inside worker process

    jobs.execute(job_id, kind, payload)
    return job_id


# register task modules
from workers.ingestion import tasks as _ingestion_tasks  # noqa: E402,F401
from workers.document_processing import tasks as _doc_tasks  # noqa: E402,F401

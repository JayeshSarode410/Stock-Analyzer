"""Scheduled/bulk ingestion: refresh snapshots for watched companies (e.g. nightly via celery beat)."""
from workers.celery_app import app


@app.task(name="workers.ingestion.refresh_company")
def refresh_company(company_id: str) -> str:
    from app import pipeline
    from app.data_sources import identity

    ident = identity.resolve(company_id)
    if not ident:
        return f"unknown {company_id}"
    ds = pipeline.ingest(ident, refresh=True)
    return ds.get("snapshot_id", "")

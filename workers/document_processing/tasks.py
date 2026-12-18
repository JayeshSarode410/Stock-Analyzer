"""Document processing off the request path (large PDFs, annual reports)."""
from workers.celery_app import app


@app.task(name="workers.documents.index_file")
def index_file(user_id: str, company_id: str | None, path: str, filename: str) -> dict:
    from pathlib import Path

    from app import research

    data = Path(path).read_bytes()
    doc = research.upload(user_id, company_id, filename, data)
    return {"doc_id": doc["_id"], "chunks": doc["chunks"]}

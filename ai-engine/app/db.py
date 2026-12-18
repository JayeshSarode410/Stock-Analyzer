"""Document store. Uses MongoDB when reachable, otherwise a JSON-file store with the same API.

Only the small subset of operations the app needs is exposed so both backends behave alike:
equality filters (plus $in), sort by one field, limit, upsert.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import DATA_DIR, settings

log = logging.getLogger("store")

COLLECTIONS = [
    "companies", "financial_statements", "market_data", "ownership", "documents",
    "research_chunks", "forecasts", "valuations", "risk_assessments",
    "management_assessments", "sentiment", "user_research", "analysis_runs",
    "watchlists", "jobs", "snapshots", "rankings",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


def _match(doc: dict, flt: dict) -> bool:
    for k, v in (flt or {}).items():
        cur = doc.get(k)
        if isinstance(v, dict) and "$in" in v:
            if cur not in v["$in"]:
                return False
        elif isinstance(v, dict) and "$ne" in v:
            if cur == v["$ne"]:
                return False
        elif cur != v:
            return False
    return True


class _Flusher(threading.Thread):
    """Writes changed file collections in the background instead of on every change.

    A collection is written at most once per FILE_STORE_FLUSH_SEC (default 2 s), and large collections less often:
    the wait grows with how long the last write took (about 10% of the time spent writing at most), so a bulk run
    over 1,000 companies does not rewrite multi-megabyte files thousands of times. Pending writes are flushed at
    exit and at the end of each job.
    """

    def __init__(self) -> None:
        super().__init__(name="file-store-flusher", daemon=True)
        self.dirty: set = set()
        self.lock = threading.Lock()
        self.delay = float(os.environ.get("FILE_STORE_FLUSH_SEC", "2"))

    def mark(self, col) -> None:
        with self.lock:
            self.dirty.add(col)

    def run(self) -> None:
        while True:
            time.sleep(0.5)
            self.flush(due_only=True)

    def flush(self, due_only: bool = False) -> None:
        with self.lock:
            cols = list(self.dirty)
        now = time.monotonic()
        for col in cols:
            if due_only and now < col.next_write:
                continue
            with self.lock:
                self.dirty.discard(col)
            try:
                col.write_now()
            except Exception:  # noqa: BLE001 - keep the data in memory and retry on the next pass
                log.exception("could not write %s; will retry", col.path.name)
                self.mark(col)


_flusher = _Flusher()
_flusher.start()


def flush_all() -> None:
    """Write every pending change to disk now (end of a job, shutdown)."""
    _flusher.flush(due_only=False)


atexit.register(flush_all)


class _FileCollection:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.next_write = 0.0
        self.docs: dict[str, dict] = {}
        if path.exists():
            try:
                self.docs = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # corrupt file -> start fresh but keep a copy
                path.rename(path.with_suffix(".corrupt.json"))
                self.docs = {}

    def _flush(self) -> None:
        """Mark changed; the background flusher writes it shortly (see _Flusher)."""
        _flusher.mark(self)

    def write_now(self) -> None:
        t0 = time.monotonic()
        with self.write_lock:
            with self.lock:
                payload = json.dumps(self.docs, default=str)
            self._write(payload)
        took = time.monotonic() - t0
        self.next_write = time.monotonic() + max(_flusher.delay, took * 10)

    def _write(self, payload: str) -> None:
        # Atomic replace, retried: sync clients (OneDrive, Dropbox) and antivirus briefly lock files on Windows.
        tmp = self.path.with_suffix(f".{threading.get_ident()}.tmp")
        for attempt in range(12):
            try:
                tmp.write_text(payload, encoding="utf-8")
                tmp.replace(self.path)
                return
            except PermissionError:
                time.sleep(0.05 * (attempt + 1))
        try:  # last resort: write in place
            self.path.write_text(payload, encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)

    def insert_one(self, doc: dict) -> str:
        with self.lock:
            doc = dict(doc)
            doc.setdefault("_id", new_id())
            self.docs[doc["_id"]] = doc
            self._flush()
            return doc["_id"]

    def insert_many(self, docs: list[dict]) -> int:
        with self.lock:
            for doc in docs:
                doc = dict(doc)
                doc.setdefault("_id", new_id())
                self.docs[doc["_id"]] = doc
            if docs:
                self._flush()
            return len(docs)

    def find(self, flt=None, sort=None, limit=0) -> list[dict]:
        with self.lock:
            out = [dict(d) for d in self.docs.values() if _match(d, flt or {})]
        if sort:
            key, direction = sort
            out.sort(key=lambda d: (d.get(key) is None, d.get(key)), reverse=direction < 0)
        return out[:limit] if limit else out

    def find_one(self, flt=None, sort=None):
        res = self.find(flt, sort, 1)
        return res[0] if res else None

    def update_one(self, flt: dict, set_fields: dict, upsert: bool = False):
        with self.lock:
            for _id, d in self.docs.items():
                if _match(d, flt):
                    d.update(set_fields)
                    self._flush()
                    return _id
            if upsert:
                doc = {**flt, **set_fields}
                return self.insert_one(doc)
        return None

    def delete_one(self, flt: dict) -> bool:
        with self.lock:
            for _id, d in list(self.docs.items()):
                if _match(d, flt):
                    del self.docs[_id]
                    self._flush()
                    return True
        return False

    def delete_many(self, flt: dict) -> int:
        with self.lock:
            ids = [i for i, d in self.docs.items() if _match(d, flt)]
            for i in ids:
                del self.docs[i]
            if ids:
                self._flush()
            return len(ids)


class _MongoCollection:
    def __init__(self, col):
        self.col = col

    def insert_one(self, doc: dict) -> str:
        doc = dict(doc)
        doc.setdefault("_id", new_id())
        self.col.insert_one(doc)
        return doc["_id"]

    def insert_many(self, docs: list[dict]) -> int:
        docs = [{"_id": new_id(), **d} if "_id" not in d else d for d in docs]
        if docs:
            self.col.insert_many(docs)
        return len(docs)

    def find(self, flt=None, sort=None, limit=0) -> list[dict]:
        cur = self.col.find(flt or {})
        if sort:
            cur = cur.sort(sort[0], sort[1])
        if limit:
            cur = cur.limit(limit)
        return list(cur)

    def find_one(self, flt=None, sort=None):
        res = self.find(flt, sort, 1)
        return res[0] if res else None

    def update_one(self, flt, set_fields, upsert=False):
        res = self.col.update_one(flt, {"$set": set_fields}, upsert=upsert)
        return res.upserted_id or (flt.get("_id") if res.matched_count else None)

    def delete_one(self, flt) -> bool:
        return self.col.delete_one(flt).deleted_count > 0

    def delete_many(self, flt) -> int:
        return self.col.delete_many(flt).deleted_count


class Store:
    def __init__(self) -> None:
        self.backend = "file"
        self._cols: dict[str, Any] = {}
        self.mongo_db = None
        try:
            from pymongo import MongoClient

            client = MongoClient(settings.MONGODB_URI, serverSelectionTimeoutMS=1500)
            client.admin.command("ping")
            self.mongo_db = client[settings.MONGODB_DB]
            self.backend = "mongodb"
            self._ensure_indexes()
        except Exception as exc:  # noqa: BLE001
            log.warning("MongoDB unavailable (%s); using JSON file store in %s", exc.__class__.__name__, DATA_DIR)

    def _ensure_indexes(self) -> None:
        db = self.mongo_db
        db.companies.create_index("company_id", unique=True)
        for name in ("financial_statements", "forecasts", "valuations", "risk_assessments",
                     "management_assessments", "sentiment", "analysis_runs", "snapshots", "documents"):
            db[name].create_index([("company_id", 1), ("created_at", -1)])
        db.research_chunks.create_index([("company_id", 1), ("user_id", 1), ("doc_type", 1)])
        db.user_research.create_index([("user_id", 1), ("company_id", 1), ("kind", 1)])
        db.jobs.create_index("created_at")

    def __getitem__(self, name: str):
        if name not in self._cols:
            if self.backend == "mongodb":
                self._cols[name] = _MongoCollection(self.mongo_db[name])
            else:
                self._cols[name] = _FileCollection(DATA_DIR / f"{name}.json")
        return self._cols[name]


store = Store()


def strip_ids(docs: Iterable[dict]) -> list[dict]:
    return [{k: v for k, v in d.items()} for d in docs]

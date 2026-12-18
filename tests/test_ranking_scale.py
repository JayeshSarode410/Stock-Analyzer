"""Two-stage ranking for large universes, driven by synthetic companies (no network)."""
import copy
from types import SimpleNamespace as NS

from app import pipeline
from app.db import flush_all, store
from helpers import dataset


def _setup(monkeypatch, n):
    ids = {f"NSE:T{i:03d}": NS(company_id=f"NSE:T{i:03d}", ticker=f"T{i:03d}", name=f"Test {i}", country="IN", cik=None)
           for i in range(n)}
    monkeypatch.setattr(pipeline.ident, "resolve", lambda q: ids.get(q.upper()))
    calls = {"light": [], "full": []}

    def fake_ingest(identity, *, refresh=False, ingest_documents=False, progress=None, light=False):
        i = int(identity.ticker[1:])
        ds = dataset(g=0.04 + 0.002 * i, price=300.0 + i)  # later tickers grow faster -> score higher
        ds = copy.deepcopy(ds)
        ds.update(company_id=identity.company_id, name=identity.name, sector=f"Sector {i % 7}", screening_only=light)
        ds["quality"] = {**(ds.get("quality") or {}), "checks": [], "warnings": [], "completeness": 1.0,
                         "data_cutoff": "2026-12-13T00:00:00+00:00", "stale": False}
        calls["light" if light else "full"].append(identity.company_id)
        return ds

    monkeypatch.setattr(pipeline, "ingest", fake_ingest)
    return list(ids), calls


def test_two_stage_screens_all_then_deep_analyses_best(monkeypatch):
    tickers, calls = _setup(monkeypatch, 60)
    progress = []
    doc = pipeline.rank_universe(tickers, user_id="scale-test", top_n=5, progress=lambda p, m="": progress.append(m))
    st = doc["stages"]
    assert st["two_stage"] and st["universe"] == 60 and st["screened"] == 60
    assert len(calls["light"]) == 60                       # stage 1 touched every company, screening data only
    assert st["deep"] == len(calls["full"]) == 15           # stage 2: 3 x top_n candidates get the full analysis
    assert len(doc["screening"]) == 60 and sum(r["advanced"] for r in doc["screening"]) == 15
    advanced = {r["company_id"] for r in doc["screening"] if r["advanced"]}
    assert set(calls["full"]) == advanced
    assert set(doc["shortlist"]["picks"]) <= advanced and len(doc["shortlist"]["picks"]) == 5
    assert any("Stage 1 of 2" in m for m in progress) and any("Stage 2 of 2" in m for m in progress)
    flush_all()
    assert store["rankings"].find_one({"_id": doc["_id"]})


def test_small_list_goes_straight_to_full_analysis(monkeypatch):
    tickers, calls = _setup(monkeypatch, 8)
    doc = pipeline.rank_universe(tickers, user_id="scale-test", top_n=3)
    assert not doc["stages"]["two_stage"] and not calls["light"] and len(calls["full"]) == 8


def test_large_shortlist_weights_are_feasible(monkeypatch):
    tickers, _ = _setup(monkeypatch, 60)
    doc = pipeline.rank_universe(tickers, user_id="scale-test", top_n=20)
    w = doc["portfolio"]["weights"]
    assert len(doc["shortlist"]["picks"]) == 20
    assert abs(sum(w.values()) - 1) < 1e-3 and all(v > 0 for v in w.values())  # weights are rounded to 4 dp


def test_stop_early_returns_partial_results(monkeypatch):
    tickers, calls = _setup(monkeypatch, 60)
    state = {"n": 0}

    def stop():
        state["n"] += 1
        return state["n"] > 25  # stop part-way through screening

    doc = pipeline.rank_universe(tickers, user_id="scale-test", top_n=5, should_stop=stop)
    assert doc["stages"]["stopped_early"] and doc["stages"]["screened"] < 60
    assert "Stopped early" in doc["method_note"]

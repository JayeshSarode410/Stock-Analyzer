"""Ingestion + analysis orchestration, persistence and audit trail."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import math
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from .agents import committee as committee_mod
from .agents import graph, lenses
from .analysis import commentary as commentary_mod
from .analysis import financials, quality
from .config import settings
from .data_sources import identity as ident
from .data_sources import market, news, screener, sec_edgar, tijori, valuepickr
from .data_sources.fetcher import AccessNotPermitted, client
from .db import new_id, now_iso, store
from .util import ok, wavg
from .forecasting import engine as fc_engine
from .forecasting import ml
from .normalization import model as norm
from .rag import ingest as rag_ingest
from .rag import store as rag_store
from .ranking import portfolio, scorer
from .risk import register
from .sentiment import analyzer
from .valuation import dcf, relative

log = logging.getLogger("pipeline")


def _short_names(name: str, ticker: str) -> list[str]:
    stem = re.sub(r"\b(limited|ltd\.?|inc\.?|corporation|corp\.?|plc|co\.?)\b", "", name, flags=re.I).strip(" .,")
    out = {stem, ticker}
    words = stem.split()
    if len(words) > 2:
        out.add(" ".join(words[:2]))
    if words and len(words[0]) >= 5:
        out.add(words[0])
    return [o for o in out if o]


# ------------------------------------------------------------------------------ ingestion

def _age_hours(snap: dict) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(snap["created_at"])).total_seconds() / 3600


def _update_price(ds: dict, identity) -> None:
    """Company data is reused for hours, but a valuation must use the latest price."""
    m = ds["market"]
    try:
        if not ok(m.get("price")):                  # saved without a price: fetch the history as well
            px = market.fetch(identity, ((ds.get("third_party") or {}).get("tijori") or {}).get("tijori_id"))
            norm.attach_prices(ds, px, market.stats(px["history"]))
            (ds.get("source_errors") or {}).pop("prices", None)
            ds["quality"] = norm.quality_checks(ds)
            return
        new = market.quote(identity.country, identity.ticker)["price"]
        ratio = new / m["price"]
        for key in ("market_cap", "pe", "pb"):
            if ok(m.get(key)):
                m[key] *= ratio
        if ok(m.get("dividend_yield")):
            m["dividend_yield"] /= ratio
        m["price"] = new
    except Exception as exc:  # noqa: BLE001 - keep the saved price rather than fail the analysis
        log.info("price not updated for %s: %s", ds.get("company_id"), exc)


def ingest(identity, *, refresh: bool = False, ingest_documents: bool = False, progress=None, light: bool = False) -> dict:
    """Fetch and normalise a company's data.

    light=True is the screening mode used for large universes: Indian companies get only the Screener financials
    (one polite request), no Tijori / ValuePickr / news / price history and no evidence indexing. A full ingest
    reuses a fresh light snapshot's Screener data instead of downloading it again.
    """
    cid = identity.company_id
    base = None  # fresh Screener-derived dataset to build a full ingest on
    if not refresh:
        snaps = store["snapshots"].find({"company_id": cid}, sort=("created_at", -1), limit=4)
        for snap in snaps:
            age, is_light = _age_hours(snap), bool(snap.get("light"))
            if light and age < settings.SCREEN_CACHE_HOURS or not light and not is_light and age < settings.CACHE_TTL_HOURS:
                ds = snap["dataset"]
                if identity.country == "US" and not ok(ds["market"].get("price")):
                    continue                    # saved before US prices were available: read the company again
                ds["snapshot_id"] = snap["_id"]
                ds["from_cache"] = True
                if not light:
                    _update_price(ds, identity)
                return ds
            if not light and is_light and base is None and age < settings.CACHE_TTL_HOURS:
                base = snap["dataset"]

    p = progress or (lambda *_: None)
    source_errors = {}
    if identity.country == "IN":
        if base is not None:
            ds = copy.deepcopy(base)
            ds["third_party"] = {k: v for k, v in (ds.get("third_party") or {}).items() if k == "screener"}
            ds["provenance"] = [x for x in ds.get("provenance", []) if x.get("source") == "Screener.in"]
            scr = {"name": ds.get("name")}
        else:
            p(10, "Fetching financial statements (Screener)")
            scr = screener.fetch(identity.ticker)
            ds = norm.from_screener(identity, scr)
        if light:
            norm.attach_prices(ds, None, None)
            return _finish_ingest(ds, cid, source_errors, light=True)
        p(20, "Fetching Tijori overview & forensics")
        try:
            tj = tijori.fetch(identity.name if identity.name != identity.ticker else scr["name"], identity.ticker)
            ds["third_party"]["tijori"] = tj
            ds["provenance"].append(tj["provenance"])
            ds["sector"] = ds.get("sector") or tj.get("sector")
            ds["tijori_sector"] = tj.get("sector")
        except Exception as exc:  # noqa: BLE001
            source_errors["tijori"] = str(exc)
            tj = {}
        p(30, "Reading ValuePickr discussion")
        try:
            vp = valuepickr.fetch(identity.name, identity.ticker)
            ds["third_party"]["valuepickr"] = vp
            ds["provenance"].append(vp["provenance"])
        except Exception as exc:  # noqa: BLE001
            source_errors["valuepickr"] = str(exc)
        p(38, "Collecting exchange announcements & news")
        events = []
        if ds["ids"].get("screener_id"):
            try:
                an = news.announcements(ds["ids"]["screener_id"])
                events += an["items"]
                if an["provenance"]:
                    ds["provenance"].append(an["provenance"])
            except Exception as exc:  # noqa: BLE001
                source_errors["announcements"] = str(exc)
        try:
            pn = news.publisher_news(_short_names(identity.name, identity.ticker), "IN")
            events += pn["items"]
            ds["provenance"].append(pn["provenance"])
        except Exception as exc:  # noqa: BLE001
            source_errors["news"] = str(exc)
        ds["events"] = events
        p(45, "Fetching price history")
        try:
            px = market.fetch(identity, tj.get("tijori_id"))
            norm.attach_prices(ds, px, market.stats(px["history"]))
        except Exception as exc:  # noqa: BLE001
            source_errors["prices"] = str(exc)
            norm.attach_prices(ds, None, None)
    else:
        if not identity.cik:
            raise ValueError(f"No SEC CIK for {identity.ticker}")
        p(10, "Fetching SEC EDGAR XBRL financials")
        sec = sec_edgar.fetch(identity.cik)
        ds = norm.from_sec(identity, sec)
        ds["events"] = [{"title": f'{f["form"]}: {f["description"]}' + (f' (items {f["items"]})' if f.get("items") else ""),
                         "summary": "", "date": f["date"], "url": f["url"], "source": "SEC EDGAR", "kind": "filing"}
                        for f in sec["filings"] if f["form"] in ("8-K", "10-Q", "10-K", "SC 13D", "DEF 14A")][:40]
        p(40, "Fetching price history")
        try:
            px = market.fetch(identity)
            norm.align_us_shares(ds, px.get("market_cap"), px["history"][-1]["close"])
            norm.attach_prices(ds, px, market.stats(px["history"]))
        except Exception as exc:  # noqa: BLE001
            source_errors["prices"] = str(exc)
            norm.attach_prices(ds, None, None)

    p(50, "Indexing evidence for research chat")
    return _finish_ingest(ds, cid, source_errors, light=False, ingest_documents=ingest_documents, p=p)


def _finish_ingest(ds: dict, cid: str, source_errors: dict, *, light: bool, ingest_documents: bool = False, p=None) -> dict:
    ds["source_errors"] = source_errors
    ds["quality"] = norm.quality_checks(ds)
    for src, err in source_errors.items():
        ds["quality"]["warnings"].append(f"{src} unavailable: {err[:160]}")
    if light:
        ds["quality"]["warnings"].append("screening data only (financial statements); news, Tijori, community and "
                                         "price history are added in the full analysis")
    ds["as_of"] = now_iso()
    ds["from_cache"] = False
    ds["screening_only"] = light

    if not light:
        _index_public_evidence(ds)
        if ingest_documents:
            _ingest_latest_transcript(ds, p or (lambda *_: None))

    snap_id = new_id()
    store["snapshots"].insert_one({"_id": snap_id, "company_id": cid, "created_at": now_iso(), "dataset": ds, "light": light,
                                   "content_hash": hashlib.sha256(json.dumps(ds["annual"], default=str).encode()).hexdigest()})
    # keep only the two newest snapshots per company so the cache does not grow without bound
    for old in store["snapshots"].find({"company_id": cid}, sort=("created_at", -1))[2:]:
        store["snapshots"].delete_one({"_id": old["_id"]})
    ds["snapshot_id"] = snap_id
    _persist_structured(ds, documents=not light)
    return ds


def _persist_structured(ds: dict, documents: bool = True) -> None:
    cid = ds["company_id"]
    store["companies"].update_one({"company_id": cid}, {
        **ds["identity"], "company_id": cid, "name": ds["name"], "sector": ds.get("sector"), "industry": ds.get("industry"),
        "currency": ds["currency"], "accounting": ds["accounting"], "updated_at": now_iso(), "ids": ds.get("ids", {})}, upsert=True)
    store["financial_statements"].insert_one({
        "_id": new_id(), "company_id": cid, "created_at": now_iso(), "basis": ds["basis"], "currency": ds["currency"],
        "unit": ds["unit"], "accounting": ds["accounting"], "fy_labels": ds["fy_labels"], "period_ends": ds["period_ends"],
        "annual": ds["annual"], "quarterly": ds["quarterly"], "ttm": ds.get("ttm"), "country": ds["country"],
        "provenance": [p for p in ds["provenance"] if p.get("source") in ("Screener.in", "SEC EDGAR XBRL companyfacts")],
        "validation": ds["quality"]["checks"], "snapshot_id": ds.get("snapshot_id")})
    m = ds["market"]
    store["market_data"].update_one({"company_id": cid}, {
        "company_id": cid, "price": m.get("price"), "market_cap": m.get("market_cap"), "stats": m.get("stats"),
        "source": m.get("price_source"), "updated_at": now_iso(),
        "adjustment_note": "adj_close adjusted for splits/dividends where the source provides it"}, upsert=True)
    if ds.get("shareholding", {}).get("labels"):
        store["ownership"].update_one({"company_id": cid}, {"company_id": cid, **ds["shareholding"], "updated_at": now_iso()}, upsert=True)
    for d in (ds.get("documents", []) if documents else [])[:30]:
        store["documents"].update_one({"company_id": cid, "url": d["url"]}, {
            "company_id": cid, "user_id": None, "title": d.get("title"), "doc_type": d.get("doc_type"), "url": d["url"],
            "date": d.get("date"), "source_class": 1, "extraction_status": d.get("extraction_status", "listed"),
            "created_at": now_iso()}, upsert=True)


def _index_public_evidence(ds: dict) -> None:
    cid = ds["company_id"]
    doc_id = f"public:{cid}"
    rag_store.remove_document(doc_id)
    pages = []
    if ds.get("about"):
        pages.append((None, f"Company profile: {ds['about']}"))
    if ds.get("key_points"):
        pages.append((None, f"Key points: {ds['key_points']}"))
    tp = ds.get("third_party") or {}
    sc = tp.get("screener") or {}
    if sc.get("pros") or sc.get("cons"):
        pages.append((None, "Screener checklist pros: " + "; ".join(sc.get("pros", [])) + "\nCons: " + "; ".join(sc.get("cons", []))))
    rag_store.add_document(company_id=cid, user_id=None, doc_id=doc_id, title=f"{ds['name']} profile", source="Screener.in",
                           doc_type="third_party", source_class=2, pages=pages, date=ds["as_of"][:10])
    tj = tp.get("tijori") or {}
    if tj:
        tpages = []
        if tj.get("snapshot"):
            tpages.append((None, "Tijori snapshot:\n" + "\n".join(tj["snapshot"])))
        if tj.get("what_to_watch"):
            tpages.append((None, "What to watch:\n" + "\n".join(f"{w['title']} ({w['window']}): {w['detail']}" for w in tj["what_to_watch"])))
        if tj.get("thesis"):
            tpages.append((None, f"Forward EPS thesis: {tj['thesis']}"))
        if tj.get("forensics"):
            tpages.append((None, "Forensic checks:\n" + "\n".join(f"{f['check']} [{f['status']}]: {f['detail']}" for f in tj["forensics"])))
        rag_store.add_document(company_id=cid, user_id=None, doc_id=doc_id, title="Tijori overview", source="Tijori Finance",
                               doc_type="third_party", source_class=2, pages=tpages, url=tj["provenance"]["url"],
                               date=tj.get("snapshot_updated"))
    vp = tp.get("valuepickr") or {}
    if vp:
        vpages = [(None, f"ValuePickr thread '{vp['title']}' opening thesis:\n{vp['thesis_post']}")]
        vpages += [(None, f"Post #{x['post_number']} ({x['created_at'][:10]}, {x['likes']} likes): {x['text']}") for x in vp["recent_posts"]]
        rag_store.add_document(company_id=cid, user_id=None, doc_id=doc_id, title=vp["title"], source="ValuePickr Forum",
                               doc_type="community", source_class=3, pages=vpages, url=vp["url"], label="community opinion")
    evs = ds.get("events", [])
    if evs:
        rag_store.add_document(company_id=cid, user_id=None, doc_id=doc_id, title="Announcements & news",
                               source="Exchange filings / news", doc_type="events", source_class=1 if ds["country"] == "US" else 2,
                               pages=[(None, "\n".join(f"{e.get('date')} [{e.get('source')}] {e['title']}. {e.get('summary', '')}" for e in evs[:40]))])


def _ingest_latest_transcript(ds: dict, p) -> None:
    docs = [d for d in ds.get("documents", []) if d.get("doc_type") == "concall_transcript"]
    if not docs:
        return
    d = docs[0]
    try:
        if not client.allowed(d["url"]):
            d["extraction_status"] = "skipped: robots.txt disallows"
            return
        p(55, "Reading latest earnings-call transcript")
        res = client.get(d["url"], timeout=40, retries=1)
        if not res.content.startswith(b"%PDF"):
            d["extraction_status"] = "skipped: not a PDF"
            return
        parsed = rag_ingest.parse(".pdf", res.content, max_pages=60)
        doc_id = f"transcript:{ds['company_id']}:{d.get('date', '')}"
        rag_store.remove_document(doc_id)
        n = rag_store.add_document(company_id=ds["company_id"], user_id=None, doc_id=doc_id, title=d["title"],
                                   source="Earnings call transcript", doc_type="transcript", source_class=1,
                                   pages=parsed["pages"], url=d["url"], date=d.get("date"), label="management commentary")
        d["extraction_status"] = f"indexed ({n} chunks)"
        ds["provenance"].append(res.provenance("Earnings call transcript", 1, d["title"]))
    except (AccessNotPermitted, Exception) as exc:  # noqa: BLE001
        d["extraction_status"] = f"failed: {str(exc)[:120]}"


# ------------------------------------------------------------------------------ panel model cache

_panel_cache: dict = {"n": -1, "model": None, "frozen": 0}


@contextlib.contextmanager
def _frozen_panel():
    """During a bulk ranking every new company would change the panel and retrain LightGBM; train once instead."""
    _panel()
    _panel_cache["frozen"] += 1
    try:
        yield
    finally:
        _panel_cache["frozen"] -= 1


def _panel():
    if _panel_cache["frozen"] and _panel_cache["n"] >= 0:
        return _panel_cache["model"]
    stmts = store["financial_statements"].find()
    latest = {}
    for s in stmts:
        if s["company_id"] not in latest or s["created_at"] > latest[s["company_id"]]["created_at"]:
            latest[s["company_id"]] = s
    n = len(latest)
    if n != _panel_cache["n"]:
        try:
            _panel_cache["model"] = ml.panel_model(list(latest.values()))
        except Exception as exc:  # noqa: BLE001 - optional model must never fail an analysis
            log.warning("panel model disabled: %s", exc)
            _panel_cache["model"] = (None, f"panel model unavailable ({exc.__class__.__name__})")
        _panel_cache["n"] = n
    return _panel_cache["model"]


# ------------------------------------------------------------------------------ analysis

def analyze(query: str, *, user_id: str | None = None, overrides: dict | None = None, override_set_id: str | None = None,
            refresh: bool = False, use_llm: bool = True, ingest_documents: bool = True, weights: dict | None = None,
            persist: bool = True, progress=None, dataset: dict | None = None, light: bool = False) -> dict:
    p = progress or (lambda *_: None)
    identity = ident.resolve(query)
    if not identity:
        raise LookupError(f"Could not identify company '{query}'")
    t0 = time.time()
    ov = dict(overrides or {})
    user_notes = []
    if user_id:
        user_notes = [{"text": n["text"], "created_at": n["created_at"]} for n in
                      store["user_research"].find({"user_id": user_id, "company_id": identity.company_id, "kind": "note"})]

    def n_ingest(s):
        ds = dataset or ingest(identity, refresh=refresh, ingest_documents=ingest_documents, progress=p, light=light)
        return {"identity": identity, "ds": ds}

    def n_commentary(s):
        # quarterly earnings-call commentary + said-vs-did check (full analysis of Indian companies only)
        if light or s["ds"].get("screening_only"):
            return {"commentary": None}
        fetch = ingest_documents or settings.COMMENTARY_IN_RANKING
        try:
            com = commentary_mod.analyse(s["ds"], fetch=fetch, use_llm=use_llm and ingest_documents, progress=p)
        except Exception as exc:  # noqa: BLE001 - commentary is additive; never fail the analysis for it
            log.warning("commentary failed for %s: %s", s["ds"].get("company_id"), exc)
            com = {"available": False, "quarters": [], "execution": None, "caveats": [f"commentary unavailable: {exc}"]}
        return {"commentary": com}

    def n_fin(s):
        p(60, "Financial analyst: diagnostics")
        return {"diag": financials.diagnostics(s["ds"])}

    def n_forecast(s):
        p(65, "Forecasting five-year scenarios")
        return {"forecast": fc_engine.build(s["ds"], s["diag"], ov, panel=_panel())}

    def n_valuation(s):
        p(72, "Valuing: DCF, reverse DCF, Monte Carlo")
        val = dcf.value(s["ds"], s["diag"], s["forecast"], ov)
        return {"valuation": val, "multiples": relative.multiples(s["ds"], s["forecast"], val["cost_of_capital"])}

    def n_sentiment(s):
        p(78, "Sentiment analyst")
        return {"sentiment": analyzer.analyze(s["ds"], user_notes)}

    def n_quality(s):
        p(82, "Business & management quality")
        bq = quality.business_quality(s["ds"], s["diag"])
        mq = quality.management_quality(s["ds"], s["diag"], s["sentiment"], s["valuation"]["cost_of_capital"]["cost_of_equity"],
                                        commentary=s.get("commentary"))
        return {"business_quality": bq, "management_quality": mq}

    def n_risk(s):
        p(86, "Risk analyst")
        return {"risk": register.build(s["ds"], s["diag"], s["forecast"], s["valuation"], s["multiples"], s["sentiment"],
                                       s["management_quality"])}

    def n_lenses(s):
        p(90, "Philosophy lenses")
        ds, d, f, v, r = s["ds"], s["diag"], s["forecast"], s["valuation"], s["multiples"]
        bq, mq = s["business_quality"], s["management_quality"]
        return {"lenses": {
            "lynch": lenses.lynch(ds, d, f, v, r, bq),
            "basant": lenses.basant(ds, d, f, v, r, bq, mq),
            "damodaran": lenses.damodaran(ds, d, f, v, r),
            "fisher": lenses.fisher(ds, d, f, s["sentiment"], bq, mq),
        }}

    def n_committee(s):
        p(95, "Investment committee synthesis")
        fs = scorer.factor_scores(s["ds"], s["diag"], s["forecast"], s["valuation"], s["multiples"], s["business_quality"],
                                  s["management_quality"], s["risk"], s["sentiment"], s["lenses"], weights)
        com = committee_mod.synthesize(s["ds"], s["diag"], s["forecast"], s["valuation"], s["multiples"], s["lenses"],
                                       s["business_quality"], s["management_quality"], s["risk"], s["sentiment"], fs,
                                       use_llm=use_llm)
        return {"factor_scores": fs, "committee": com}

    nodes = [("ingest", n_ingest), ("earnings_call_commentary", n_commentary), ("financial_analyst", n_fin), ("forecaster", n_forecast), ("valuation", n_valuation),
             ("sentiment_analyst", n_sentiment), ("quality", n_quality), ("risk_analyst", n_risk),
             ("philosophy_lenses", n_lenses), ("investment_committee", n_committee)]
    state, runner = graph.run(nodes, {"query": query, "user_id": user_id or "", "overrides": ov})
    ds = state["ds"]
    run = _assemble(ds, state, runner, user_id, ov, override_set_id, time.time() - t0)
    if persist:
        _persist_run(run)
    p(100, "Done")
    return run


def _public_ds(ds: dict) -> dict:
    keep = {k: v for k, v in ds.items() if k not in ("market",)}
    m = dict(ds["market"])
    hist = m.pop("history", None) or []
    m["history"] = hist[-1300:]
    keep["market"] = m
    return keep


def _assemble(ds, s, runner, user_id, ov, override_set_id, secs) -> dict:
    return {
        "_id": new_id(),
        "company_id": ds["company_id"],
        "name": ds["name"],
        "user_id": user_id,
        "created_at": now_iso(),
        "model_version": settings.MODEL_VERSION,
        "runner": runner,
        "duration_sec": round(secs, 1),
        "data_cutoff": ds["quality"]["data_cutoff"],
        "snapshot_id": ds.get("snapshot_id"),
        "from_cache": ds.get("from_cache"),
        "scenario_type": "revised" if ov else "baseline",
        "overrides": ov,
        "override_set_id": override_set_id,
        "dataset": _public_ds(ds),
        "financials": s["diag"],
        "forecast": s["forecast"],
        "valuation": s["valuation"],
        "multiples": s["multiples"],
        "sentiment": s["sentiment"],
        "business_quality": s["business_quality"],
        "management_quality": s["management_quality"],
        "commentary": s.get("commentary"),
        "risk": s["risk"],
        "lenses": s["lenses"],
        "factor_scores": s["factor_scores"],
        "committee": s["committee"],
        "disclaimer": ("Personal research tool. Outputs are model estimates from public data and your inputs; "
                       "they are not investment advice or recommendations."),
    }


def _persist_run(run: dict) -> None:
    store["analysis_runs"].insert_one(run)
    cid, rid, ts = run["company_id"], run["_id"], run["created_at"]
    common = {"company_id": cid, "run_id": rid, "created_at": ts, "user_id": run["user_id"],
              "scenario_type": run["scenario_type"], "model_version": run["model_version"]}
    store["forecasts"].insert_one({"_id": new_id(), **common, "forecast": run["forecast"]})
    store["valuations"].insert_one({"_id": new_id(), **common, "valuation": run["valuation"], "multiples": run["multiples"]})
    store["risk_assessments"].insert_one({"_id": new_id(), **common, "risk": run["risk"]})
    store["management_assessments"].insert_one({"_id": new_id(), **common, "management_quality": run["management_quality"],
                                                "business_quality": run["business_quality"]})
    store["sentiment"].insert_one({"_id": new_id(), **common, "sentiment": run["sentiment"]})


def commentary_stale(run: dict) -> bool:
    """True when a saved analysis has no earnings-call section, or one made by an older version of the reader."""
    com = run.get("commentary")
    return not com or com.get("version") != commentary_mod.EXTRACT_VERSION


def refresh_commentary(run: dict) -> dict:
    """Re-read the earnings calls for a saved analysis and store the result on it (no full re-analysis).

    Transcripts already read are taken from the cache, so this is about 1.5 s per new call transcript.
    """
    com = commentary_mod.analyse(run["dataset"], fetch=True, use_llm=False)
    fields = {"commentary": com}
    try:  # keep the management-quality criteria in step with the new call reading
        fields["management_quality"] = quality.management_quality(
            run["dataset"], run["financials"], run.get("sentiment"),
            ((run.get("valuation") or {}).get("cost_of_capital") or {}).get("cost_of_equity"), commentary=com)
    except Exception as exc:  # noqa: BLE001 - the call section is what was asked for
        log.info("management quality not refreshed for %s: %s", run.get("company_id"), exc)
    store["analysis_runs"].update_one({"_id": run["_id"]}, fields)
    return fields


_narrative_lock = threading.Lock()


def ensure_narrative(run: dict) -> dict:
    """Write the AI narrative for a saved analysis that has none (made by the picker or the assistant) and save it."""
    with _narrative_lock:                      # one at a time: a second page asking for the same run waits and reuses it
        saved = store["analysis_runs"].find_one({"_id": run["_id"]}) or run
        com = saved["committee"]
        if com.get("narrative"):
            return com
        res = committee_mod.write_narrative(saved["dataset"], saved["financials"], saved["forecast"], saved["valuation"], saved["multiples"],
                                            saved["lenses"], saved["business_quality"], saved["management_quality"], saved["risk"], saved["sentiment"])
        if res:
            com = {**com, "narrative": res, "narrative_source": "llm"}
            store["analysis_runs"].update_one({"_id": saved["_id"]}, {"committee": com})
        return com


def current(run: dict | None) -> dict | None:
    """Bring the simulation of a saved analysis up to date, with every score that uses it, and save the result.
    Uses only data stored in the run, so it takes milliseconds and changes nothing else."""
    val = (run or {}).get("valuation") or {}
    mc = val.get("monte_carlo")
    if not mc or mc.get("model") == dcf.MC_VERSION or not val.get("inputs") or run["dataset"].get("is_financial"):
        return run
    try:
        ds, d, f, rel = run["dataset"], run["financials"], run["forecast"], run["multiples"]
        val = {**val, "monte_carlo": dcf.simulate(ds, f, val["inputs"], val["cost_of_capital"], val.get("price"))}
        lens = {**run["lenses"], "damodaran": lenses.damodaran(ds, d, f, val, rel)}
        new = scorer.factor_scores(ds, d, f, val, rel, run["business_quality"], run["management_quality"], run["risk"], run["sentiment"], lens)
        old = run["factor_scores"]
        factors = {k: new["factors"].get(k) if k in ("valuation", "investor_lenses") else v for k, v in old["factors"].items()}
        overall = wavg((factors[k], old["weights"].get(k, 0)) for k in factors)       # with the weights this run was made with
        fs = {**old, "factors": factors, "philosophy_average": new["philosophy_average"], "overall": round(overall, 1) if ok(overall) else None}
        com = committee_mod.synthesize(ds, d, f, val, rel, lens, run["business_quality"], run["management_quality"], run["risk"],
                                       run["sentiment"], fs, use_llm=False)
        com.update(narrative=run["committee"].get("narrative"), narrative_source=run["committee"].get("narrative_source"))
        fields = {"valuation": val, "lenses": lens, "factor_scores": fs, "committee": com}
    except Exception as exc:  # noqa: BLE001 - an old analysis that cannot be updated is still shown as it was
        log.warning("simulation not updated for %s: %s", run.get("company_id"), exc)
        return run
    store["analysis_runs"].update_one({"_id": run["_id"]}, fields)
    return {**run, **fields}


def latest_run(company_id: str, user_id: str | None = None, baseline_only: bool = True) -> dict | None:
    flt = {"company_id": company_id}
    if baseline_only:
        flt["scenario_type"] = "baseline"
    runs = store["analysis_runs"].find(flt, sort=("created_at", -1), limit=10)
    for r in runs:
        if r.get("user_id") in (None, user_id):
            return current(r)
    return None


# ------------------------------------------------------------------------------ scenario comparison

def compare(company: str, user_id: str, overrides: dict, override_set_id: str | None = None, progress=None) -> dict:
    identity = ident.resolve(company)
    if not identity:
        raise LookupError(company)
    p = progress or (lambda *_: None)
    p(5, "Loading baseline")
    base = latest_run(identity.company_id, user_id)
    ds = ingest(identity, progress=p)
    if not base:
        base = analyze(company, user_id=user_id, use_llm=False, dataset=ds, progress=p)
    p(60, "Running revised scenario with your assumptions")
    rev = analyze(company, user_id=user_id, overrides=overrides, override_set_id=override_set_id, use_llm=False,
                  dataset=ds, progress=lambda *_: None)

    def pick(run):
        b = run["forecast"]["scenarios"]["base"]
        return {"sales_cagr": b["cagr_5y"]["sales"], "eps_cagr": b["cagr_5y"]["eps"], "pat_cagr": b["cagr_5y"]["pat"],
                "avg_margin": b["avg_ebitda_margin"], "sales_y5": b["rows"]["sales"][-1], "eps_y5": b["rows"]["eps"][-1],
                "value_per_share": run["valuation"].get("intrinsic_value_per_share"),
                "margin_of_safety": run["valuation"].get("margin_of_safety"), "overall_score": run["factor_scores"]["overall"]}

    return {"company_id": identity.company_id, "baseline_run_id": base["_id"], "revised_run_id": rev["_id"],
            "overrides": overrides, "baseline": pick(base), "revised": pick(rev),
            "years": rev["forecast"]["years"],
            "series": {"baseline_sales": base["forecast"]["scenarios"]["base"]["rows"]["sales"],
                       "revised_sales": rev["forecast"]["scenarios"]["base"]["rows"]["sales"],
                       "baseline_eps": base["forecast"]["scenarios"]["base"]["rows"]["eps"],
                       "revised_eps": rev["forecast"]["scenarios"]["base"]["rows"]["eps"]},
            "note": "Revised scenario uses your labelled assumptions; the baseline analysis is unchanged."}


# ------------------------------------------------------------------------------ bulk ranking

def _compact(run: dict, advanced: bool) -> dict:
    """The parts of an analysis the shortlist and the screening table need (keeps a 1,000-row ranking small)."""
    v = run["valuation"]
    return {
        "company_id": run["company_id"], "name": run["name"], "sector": run["dataset"].get("sector"),
        "run_id": run["_id"] if advanced else None, "factor_scores": run["factor_scores"],
        "risk": {"hard_warnings": run["risk"].get("hard_warnings", []), "risk_score": run["risk"].get("risk_score"),
                 "risks": [{"risk": x["risk"], "severity": x["severity"]} for x in run["risk"].get("risks", [])]},
        "valuation": {"price": v.get("price"), "margin_of_safety": v.get("margin_of_safety"),
                      "intrinsic_value_per_share": v.get("intrinsic_value_per_share"),
                      "scenarios": {k: {"per_share": (x or {}).get("per_share")} for k, x in (v.get("scenarios") or {}).items()},
                      "monte_carlo": {"percentiles": (v.get("monte_carlo") or {}).get("percentiles"),
                                      "prob_above_price": (v.get("monte_carlo") or {}).get("prob_above_price")}},
        "quality": {"completeness": run["dataset"].get("quality", {}).get("completeness")},
        "lens_scores": run["committee"]["lens_scores"], "sentiment_label": run["sentiment"]["label"],
        "growth": run["forecast"]["scenarios"]["base"]["cagr_5y"],
        "execution": _execution_brief(run.get("commentary")),
    }


def _execution_brief(com: dict | None) -> dict | None:
    if not com or not com.get("available"):
        return None
    ex = com.get("execution") or {}
    ol = com.get("outlook") or {}
    return {"score": ex.get("score"), "rating": ex.get("rating"), "counts": ex.get("counts"),
            "tone": (com.get("latest") or {}).get("tone", {}).get("score"), "tone_trend": (com.get("tone_trend") or {}).get("direction"),
            "outlook_score": ol.get("score"), "outlook_rating": ol.get("rating")}


def _gate(r: dict) -> list[str]:
    reasons = list(r["risk"].get("hard_warnings", []))
    if (r.get("quality") or {}).get("completeness", 1) < 0.6:
        reasons.append("insufficient data quality")
    if not ok(r["factor_scores"].get("overall")):
        reasons.append("could not compute an overall score")
    return reasons


def _parallel(items, fn, workers, on_done, should_stop):
    """Run fn over items in a thread pool; on_done(i, item, result, error) after each. Stops submitting on request."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def guarded(item):
        if should_stop():
            return item, None, "stopped"
        try:
            return item, fn(item), None
        except Exception as exc:  # noqa: BLE001 - one bad ticker must not sink a 1,000-stock run
            log.warning("ranking: %s failed: %s", item, exc)
            return item, None, str(exc)[:200]

    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="rank") as ex:
        futs = [ex.submit(guarded, it) for it in items]
        for i, f in enumerate(as_completed(futs), 1):
            item, res, err = f.result()
            on_done(i, item, res, err)


def _eta(t0: float, done: int, total: int) -> str:
    if done < 3:
        return ""
    left = (time.time() - t0) / done * (total - done)
    return f" · about {int(left // 60)} min {int(left % 60)} s left" if left >= 60 else f" · about {int(left)} s left"


def rank_universe(tickers: list[str], *, user_id: str | None, weights: dict | None = None, top_n: int = 5,
                  refresh: bool = False, progress=None, should_stop=None) -> dict:
    """Rank up to RANK_MAX_TICKERS companies and pick the top_n for concentrated research.

    Small lists get the full analysis directly. Larger lists run in two stages:
      1. Screen: every company analysed on its financial statements only (one Screener request each, cached for
         SCREEN_CACHE_HOURS), in parallel within each site's polite rate limit. Hard-warning gates apply here.
      2. Deep: the best DEEP_MULTIPLIER x top_n survivors get the full analysis (Tijori, ValuePickr, news, prices),
         and the shortlist - with its gates, diversification and weights - is chosen from them.
    should_stop() lets the user stop early: the run then finishes with the companies processed so far.
    """
    p = progress or (lambda *_: None)
    stop = should_stop or (lambda: False)
    p(1, "Matching names and tickers to listed companies")
    # Resolve every entry up front: names like 'Infosys Ltd.' map to NSE:INFY, duplicates ('TCS' and 'Tata Consultancy
    # Services Ltd.') collapse to one company, and unrecognised entries are reported instead of failing one by one.
    resolved = ident.resolve_many([t for t in tickers if t and t.strip()][: settings.RANK_MAX_TICKERS * 2])
    uniq = [m["company_id"] for m in resolved["matched"]][: settings.RANK_MAX_TICKERS]
    unresolved = [{"company_id": q, "name": q, "stage": "input",
                   "reason": "not recognised as a listed company - use the NSE symbol (REITs/InvITs are not supported)"}
                  for q in resolved["unmatched"]]
    if not uniq:
        raise LookupError("None of the entries could be matched to a listed company. Use NSE symbols such as TCS, INFY.")
    n = len(uniq)
    cutoff = now_iso()
    deep_n = min(n, max(int(math.ceil(top_n * settings.DEEP_MULTIPLIER)), top_n + 10,
                        min(settings.DEEP_MAX, int(math.ceil(n * settings.DEEP_FRACTION)))))
    two_stage = n > max(deep_n, 15)
    stats = {"universe": n, "two_stage": two_stage, "screened": 0, "screen_failed": 0, "deep": 0, "stopped_early": False,
             "entries": len(tickers), "unrecognised": len(unresolved), "duplicates_merged": len(resolved["duplicates"])}
    screened_rows, excluded_early = [], []
    t_all = time.time()

    with _frozen_panel():
        # ---------------- stage 1: screen everything on fundamentals
        if two_stage:
            t0 = time.time()
            results1 = []

            def screen(t):
                return _compact(analyze(t, user_id=user_id, refresh=refresh, use_llm=False, ingest_documents=False,
                                        weights=weights, persist=False, light=True), advanced=False)

            def done1(i, t, row, err):
                if err == "stopped":
                    stats["stopped_early"] = True
                elif err:
                    stats["screen_failed"] += 1
                    excluded_early.append({"company_id": t, "name": t, "reason": f"analysis failed: {err}", "stage": "screen"})
                else:
                    results1.append(row)
                p(int(3 + 62 * i / n), f"Stage 1 of 2 - screening fundamentals: {i}/{n} done{_eta(t0, i, n)}")

            _parallel(uniq, screen, settings.RANK_WORKERS, done1, stop)
            stats["screened"] = len(results1)
            stats["screen_seconds"] = round(time.time() - t0)
            eligible = []
            for r in results1:
                reasons = _gate(r)
                if reasons:
                    excluded_early.append({"company_id": r["company_id"], "name": r["name"], "reason": "; ".join(sorted(set(reasons))),
                                           "stage": "screen"})
                else:
                    eligible.append(r)
            eligible.sort(key=scorer.risk_adjusted, reverse=True)
            candidates = [r["company_id"] for r in eligible[:deep_n]]
            advanced = set(candidates)
            for i, r in enumerate(sorted(results1, key=lambda x: (ok(x["factor_scores"].get("overall")), scorer.risk_adjusted(x)), reverse=True), 1):
                fs = r["factor_scores"]
                screened_rows.append({"rank": i, "company_id": r["company_id"], "name": r["name"], "sector": r.get("sector"),
                                      "screen_score": fs.get("overall"), "risk_adjusted": round(scorer.risk_adjusted(r), 1) if ok(fs.get("overall")) else None,
                                      "factors": fs.get("factors"), "philosophy_average": fs.get("philosophy_average"),
                                      "margin_of_safety": r["valuation"].get("margin_of_safety"),
                                      "sales_cagr_5y": r["growth"].get("sales"), "eps_cagr_5y": r["growth"].get("eps"),
                                      "advanced": r["company_id"] in advanced,
                                      "gate": next((x["reason"] for x in excluded_early if x["company_id"] == r["company_id"]), None)})
            if stats["stopped_early"] and not candidates:
                raise RuntimeError("Stopped before any company finished screening.")
        else:
            candidates = uniq
        # Stopping during screening still finishes the (short) full analysis of the best companies found so far;
        # only a stop requested while stage 2 is running cuts stage 2 short.
        stage2_stop = (lambda: False) if stats["stopped_early"] else stop

        # ---------------- stage 2: full analysis of the candidates
        stats["deep"] = len(candidates)
        results, returns = [], {}
        t1 = time.time()
        base = 65 if two_stage else 3
        span = 27 if two_stage else 89
        label = "Stage 2 of 2 - full analysis" if two_stage else "Full analysis"

        def deep(t):
            return analyze(t, user_id=user_id, refresh=refresh, use_llm=False, ingest_documents=False, weights=weights)

        def done2(i, t, run, err):
            if err == "stopped":
                stats["stopped_early"] = True
            elif err:
                results.append({"company_id": t, "name": t, "error": err})
            else:
                hist = run["dataset"]["market"].get("history") or []
                returns[run["company_id"]] = market.daily_returns(hist)
                results.append(_compact(run, advanced=True))
            p(int(base + span * i / max(1, len(candidates))), f"{label}: {i}/{len(candidates)} done{_eta(t1, i, len(candidates))}")

        _parallel(candidates, deep, min(4, settings.RANK_WORKERS), done2, stage2_stop)
        stats["deep_seconds"] = round(time.time() - t1)

    if not [r for r in results if not r.get("error")]:
        if stats["stopped_early"]:
            raise RuntimeError("Stopped before any company finished the full analysis.")
    p(95, "Selecting shortlist and weights")
    # sector cap and weight bounds scale with the shortlist size (2 per sector / 10-35% suit five picks)
    sl = scorer.shortlist(results, returns, top_n=top_n, max_per_sector=max(2, math.ceil(top_n / 4)))
    sl["excluded"] = unresolved + excluded_early + sl["excluded"]
    picks = [r for r in results if r.get("company_id") in sl["picks"]]
    exp = [scorer._expected(r["valuation"])["expected_return_3y"] for r in picks]
    k = max(1, len(picks))
    weights_out = portfolio.optimise([r["company_id"] for r in picks], exp, returns,
                                     min_w=min(0.10, 0.5 / k), max_w=max(0.35, 1.0 / k))
    stats["seconds"] = round(time.time() - t_all)
    doc = {"_id": new_id(), "user_id": user_id, "created_at": now_iso(), "data_cutoff": cutoff,
           "universe": uniq, "weights_version": scorer.WEIGHTS_VERSION, "top_n": top_n,
           "factor_weights": {**scorer.DEFAULT_WEIGHTS, **(weights or {})},
           "shortlist": sl, "portfolio": weights_out, "stages": stats, "screening": screened_rows,
           "trade_off": ("Minimum risk and maximum growth compete: the shortlist favours high overall scores but penalises "
                         "heavy bear-case downside and limits sector/correlation overlap. Concentration increases risk."),
           "disclaimer": "Research prioritisation only - not a recommendation to buy or sell."}
    if two_stage:
        doc["method_note"] = (f"Two-stage run: {stats['screened']} companies screened on financial statements, the best "
                              f"{stats['deep']} given the full analysis (filings, Tijori, community, news, prices), and the "
                              f"shortlist chosen from those.")
    if stats["stopped_early"]:
        doc["method_note"] = (doc.get("method_note", "") + " Stopped early at your request: results cover the companies "
                              f"processed before stopping ({stats['screened'] if two_stage else stats['deep']} of {n}).").strip()
    store["rankings"].insert_one(doc)
    p(100, "Done")
    return doc


# ------------------------------------------------------------------------------ earnings-call reports (many stocks)

def _calls_row(identity, ds: dict, com: dict) -> dict:
    from .ranking.dossier import commentary_digest

    ex = (com or {}).get("execution") or {}
    latest = (com or {}).get("latest") or {}
    trend = (com or {}).get("tone_trend") or {}
    return {
        "company_id": identity.company_id, "name": ds.get("name") or identity.name, "sector": ds.get("sector"),
        "available": bool(com and com.get("available")),
        "quarters_read": len((com or {}).get("quarters") or []),
        "latest_label": latest.get("label"), "latest_date": latest.get("date"),
        "tone": (latest.get("tone") or {}).get("score"), "tone_direction": trend.get("direction"),
        "tone_slope": trend.get("slope_per_quarter"),
        "themes": [t.get("theme") for t in (latest.get("themes") or [])[:3]],
        "analyst_focus": (latest.get("analyst_focus") or [])[:3],
        "guidance_count": sum(len(q.get("guidance") or []) for q in (com or {}).get("quarters") or []),
        "execution_score": ex.get("score"), "execution_rating": ex.get("rating"), "counts": ex.get("counts") or {},
        "revisions": len(ex.get("revisions") or []),
        "outlook_score": ((com or {}).get("outlook") or {}).get("score"),
        "outlook_rating": ((com or {}).get("outlook") or {}).get("rating"),
        "outlook_bias": ((com or {}).get("outlook") or {}).get("bias"),
        "outlook_counts": ((com or {}).get("outlook") or {}).get("counts") or {},
        "summary": (com or {}).get("summary"),
        "commentary": commentary_digest(com),
    }


def calls_report(tickers: list[str], *, user_id: str | None, use_llm: bool = False, refresh: bool = False,
                 progress=None, should_stop=None) -> dict:
    """Earnings-call commentary and the said-vs-did check for every company in a list.

    Each company needs its Screener page (financials + the list of concall transcripts, cached for SCREEN_CACHE_HOURS)
    and up to COMMENTARY_QUARTERS transcript PDFs (each read once, then cached). No valuation or forecasting runs here.
    """
    p = progress or (lambda *_: None)
    stop = should_stop or (lambda: False)
    p(1, "Matching names and tickers to listed companies")
    resolved = ident.resolve_many([t for t in tickers if t and t.strip()][: settings.RANK_MAX_TICKERS * 2])
    ids = {m["company_id"]: m for m in resolved["matched"]}
    uniq = list(ids)[: settings.RANK_MAX_TICKERS]
    if not uniq:
        raise LookupError("None of the entries matched a listed company - use NSE symbols or full company names")
    n = len(uniq)
    llm_ok = bool(use_llm)
    rows, failed = [], [{"company_id": q, "name": q, "reason": "not recognised as a listed company"} for q in resolved["unmatched"]]
    t0 = time.time()

    def one(cid):
        identity = ident.resolve(cid)
        ds = ingest(identity, refresh=refresh, light=True)
        com = commentary_mod.analyse(ds, fetch=True, use_llm=llm_ok)
        return _calls_row(identity, ds, com)

    def done(i, cid, row, err):
        if err == "stopped":
            pass
        elif err:
            failed.append({"company_id": cid, "name": ids.get(cid, {}).get("name") or cid, "reason": f"failed: {err}"})
        else:
            rows.append(row)
        p(int(3 + 94 * i / n), f"Reading earnings calls: {i}/{n} companies done{_eta(t0, i, n)}")

    # transcripts come from one site (BSE) and the AI model runs one call at a time, so keep the pool modest
    _parallel(uniq, one, 1 if llm_ok else min(4, settings.RANK_WORKERS), done, stop)
    rows.sort(key=lambda r: (r["available"], r["execution_score"] if ok(r["execution_score"]) else -1), reverse=True)
    doc = {
        "_id": new_id(), "user_id": user_id, "created_at": now_iso(), "universe": tickers[:2000],
        "items": rows, "failed": failed, "use_llm": llm_ok,
        "stats": {"entries": len(tickers), "companies": n, "analysed": len(rows),
                  "with_calls": sum(1 for r in rows if r["available"]),
                  "scored": sum(1 for r in rows if ok(r["execution_score"])),
                  "outlook_scored": sum(1 for r in rows if ok(r["outlook_score"])),
                  "unrecognised": len(resolved["unmatched"]), "duplicates_merged": len(resolved.get("duplicates") or []),
                  "stopped_early": stop(), "seconds": round(time.time() - t0)},
        "method_note": ("Tone, themes, guidance and commitments are read from the management sections of each earnings-call "
                        "transcript. Numeric guidance is checked against reported results; dated commitments against what "
                        "management said on later calls. Read the quotes before relying on a verdict. Not investment advice."),
    }
    store["call_reports"].insert_one(doc)
    p(100, "Done")
    return doc

"""Earnings-call commentary, the said-vs-did check, name resolution and the ranking criteria (no network)."""
from app.analysis import commentary as C
from app.data_sources import identity as I
from app.data_sources.identity import Identity
from app.ranking import scorer

COVER = """Polywire Industries Limited
To BSE Limited
Sub: Transcript of the {q} Earnings Conference Call
"""


def _call(quarter_fy: str, mgmt: str, analyst_q: str = "What is the outlook for margins next year?") -> str:
    return COVER.format(q=quarter_fy) + f"""
Polywire Industries Limited
Moderator:
Ladies and gentlemen, welcome to the {quarter_fy} earnings call of Polywire Industries. I now hand over to Mr. Ravi Kumar.
Ravi Kumar:
Thank you. {mgmt}
Moderator:
Thank you. The next question is from the line of Anil Mehta from ABC Securities. Please go ahead.
Anil Mehta:
{analyst_q} And how is demand?
Ravi Kumar:
Demand remains robust and we are confident about the year ahead.
Polywire Industries Limited
"""


OLD = _call("Q4 FY25", "Revenues grew 18% YoY to a record level with strong momentum. "
            "For FY26 we expect revenue growth of 15% to 20% for the company. "
            "We expect EBITDA margins of 14% to 15% for the full year FY26. "
            "In the cables business we expect EBITDA margins of 25% to 30% by FY26. "
            "We will commission the new Halol plant by Q2 of FY26 with a capacity of 2 million units.")
NEW = _call("Q2 FY26", "Revenues grew 24% YoY, a strong and healthy quarter. "
            "The new Halol plant was commissioned in August and is ramping up well. "
            "We remain confident of strong growth going forward.")


def _ds():
    return {
        "company_id": "NSE:POLYW", "country": "IN",
        "fy_labels": ["FY2024", "FY2025", "FY2026"],
        "annual": {"sales": [1000.0, 1100.0, 1342.0], "ebitda": [130.0, 140.0, 161.0], "net_profit": [80, 90, 110],
                   "wc_days": [60, 55, 50], "borrowings": [100, 80, 50], "equity": [500, 600, 700]},
        "quarterly": {"labels": ["Jun 2025", "Sep 2025"], "sales": [320.0, 340.0], "ebitda": [40.0, 42.0]},
        "documents": [{"doc_type": "concall_transcript", "url": "u-new", "date": "Nov 2025", "title": "Concall Transcript Nov 2025"},
                      {"doc_type": "concall_transcript", "url": "u-old", "date": "May 2025", "title": "Concall Transcript May 2025"}],
    }


def _patch_load(monkeypatch):
    texts = {"u-old": OLD, "u-new": NEW}

    def fake_load(company_id, d, fetch):
        return {"_id": d["url"], "url": d["url"], "date": d["date"], "extract": C.extract(texts[d["url"]], d["date"])}, "local"

    monkeypatch.setattr(C, "_load", fake_load)


def test_extract_separates_management_from_analysts_and_reads_guidance():
    ex = C.extract(OLD, "May 2025")
    assert ex["period"]["label"] == "Q4 FY25" and ex["period"]["current_fy"] == 2026
    assert ex["management_speakers"] == ["Ravi Kumar"]
    assert ex["tone"]["positive_terms"] > ex["tone"]["caution_terms"]
    g = {(x["metric"], x["scope"]): x for x in ex["guidance"]}
    rev = g[("revenue_growth", "company")]
    assert (rev["low"], rev["high"], rev["period_fy"]) == (15.0, 20.0, 2026)
    assert g[("ebitda_margin", "company")]["low"] == 14.0
    assert ("ebitda_margin", "segment") in g                       # the cables-business target is not company-wide
    assert any("Halol" in c["quote"] for c in ex["commitments"])
    assert not any("demand" in x["quote"].lower() and "?" in x["quote"] for x in ex["guidance"])  # analyst text ignored


def test_execution_checks_guidance_against_reported_results(monkeypatch):
    _patch_load(monkeypatch)
    out = C.analyse(_ds(), fetch=True, use_llm=False)
    assert out["available"] and [q["label"] for q in out["quarters"]] == ["Q4 FY25", "Q2 FY26"]
    checks = out["execution"]["checks"]
    by = {(c["metric"], c["scope"]): c for c in checks if c["type"] == "guidance"}
    rev = by[("revenue_growth", "company")]
    assert rev["outcome"] == "delivered" and abs(rev["actual"] - 22.0) < 0.1      # 1342 / 1100 - 1
    mg = by[("ebitda_margin", "company")]
    assert mg["outcome"] == "missed" and abs(mg["actual"] - 12.0) < 0.1           # 161 / 1342 = 12.0% vs 14-15%
    assert by[("ebitda_margin", "segment")]["outcome"] == "not_verifiable"
    plant = next(c for c in checks if c["type"] == "commitment" and "Halol" in c["quote"])
    assert plant["outcome"] == "delivered" and "commissioned" in plant["update"]["text"]
    ex = out["execution"]
    assert ex["score"] is not None and 40 < ex["score"] < 90
    assert "execution record" in out["summary"]


def test_management_quality_uses_execution_record():
    from app.analysis import quality
    from helpers import dataset
    from app.analysis import financials

    ds = dataset()
    diag = financials.diagnostics(ds)
    com = {"execution": {"score": 20.0, "rating": "often misses", "counts": {"missed": 3}, "revisions": []}}
    base = quality.management_quality(ds, diag, {}, 0.12)
    worse = quality.management_quality(ds, diag, {}, 0.12, commentary=com)
    assert any("Delivery on past guidance" in c["criterion"] for c in worse["criteria"])
    assert worse["score"] < base["score"]


def test_non_indian_or_missing_transcripts_degrade_gracefully():
    assert C.analyse({"country": "US", "documents": []})["available"] is False
    assert C.analyse({"country": "IN", "documents": []})["available"] is False


def test_names_resolve_to_nse_not_us_adrs(monkeypatch):
    india = [Identity("NSE:INFY", "INFY", "Infosys Limited", "NSE", "IN", "INR", isin="INE009A01021"),
             Identity("NSE:M&M", "M&M", "Mahindra & Mahindra Limited", "NSE", "IN", "INR"),
             Identity("NSE:JKCEMENT", "JKCEMENT", "JK Cement Limited", "NSE", "IN", "INR"),
             Identity("NSE:AJANTPHARM", "AJANTPHARM", "Ajanta Pharma Limited", "NSE", "IN", "INR"),
             Identity("NSE:TCS", "TCS", "Tata Consultancy Services Limited", "NSE", "IN", "INR")]
    us = [Identity("US:INFY", "INFY", "INFOSYS LTD", "US", "US", "USD", cik="1"),
          Identity("US:AAPL", "AAPL", "Apple Inc.", "US", "US", "USD", cik="2")]
    monkeypatch.setattr(I, "_india", lambda: india)
    monkeypatch.setattr(I, "_us", lambda: us)
    monkeypatch.setattr(I, "_index", {})
    assert I.resolve("Infosys Ltd.").company_id == "NSE:INFY"
    assert I.resolve("Mahindra and Mahindra Ltd").company_id == "NSE:M&M"
    assert I.resolve("J.K. Cement Ltd.").company_id == "NSE:JKCEMENT"
    assert I.resolve("Ajanta Pharmaceuticals Ltd.").company_id == "NSE:AJANTPHARM"
    assert I.resolve("INE009A01021").company_id == "NSE:INFY"
    assert I.resolve("Apple").company_id == "US:AAPL"
    res = I.resolve_many(["TCS", "Tata Consultancy Services Ltd.", "Company Name", "Infosys Ltd."])
    assert [m["company_id"] for m in res["matched"]] == ["NSE:TCS", "NSE:INFY"]
    assert res["unmatched"] == ["Company Name"] and len(res["duplicates"]) == 1


def test_lenses_count_in_overall_and_financials_share_a_sector_cap():
    assert "investor_lenses" in scorer.DEFAULT_WEIGHTS
    assert scorer.sector_group("Banks") == scorer.sector_group("Insurance") == scorer.sector_group("Finance - NBFC") == "Financials"
    assert scorer.sector_group("IT - Software") == "IT"


def test_section_headings_are_not_speakers_and_restated_deadlines_count_as_delayed(monkeypatch):
    late_new = _call("Q2 FY26", "Revenues grew 24% YoY. Lighting:\nThe new Halol plant is now expected to be commissioned by Q4 of this fiscal "
                     "with a capacity of 2 million units.")
    ex = C.extract(late_new, "Nov 2025")
    assert ex["management_speakers"] == ["Ravi Kumar"]            # 'Lighting:' is a heading, not a person
    texts = {"u-old": OLD, "u-new": late_new}
    monkeypatch.setattr(C, "_load", lambda cid, d, fetch: ({"_id": d["url"], "url": d["url"], "date": d["date"],
                                                            "extract": C.extract(texts[d["url"]], d["date"])}, "local"))
    out = C.analyse(_ds(), fetch=True, use_llm=False)
    halol = [c for c in out["execution"]["checks"] if c["type"] == "commitment" and "Halol" in c["quote"]][0]
    assert halol["outcome"] == "delayed" and "Q4" in halol["update"]["text"]


def test_news_about_another_company_is_not_a_governance_flag():
    from app.analysis.quality import _governance_hit
    ds = {"company_id": "NSE:BSE", "name": "BSE Ltd"}
    other = {"kind": "news", "title": "<![CDATA[SpiceJet's BSE trading trouble: SAT refuses to overturn BSE's suspension]]>",
             "summary": "The airline faces insolvency proceedings at the NCLT."}
    assert _governance_hit(other, ds) is None
    unrelated_body = {"kind": "news", "title": "BSE shares hit record high", "summary": "Lender X faces insolvency."}
    assert _governance_hit(unrelated_body, ds) is None
    own_news = {"kind": "news", "title": "BSE fined: SEBI order imposes penalty on BSE", "summary": ""}
    assert _governance_hit(own_news, ds)["source"] == "news"
    filing = {"kind": "announcement", "title": "Disclosure", "summary": "Receipt of show cause notice from SEBI"}
    assert _governance_hit(filing, ds)["source"] == "filing"

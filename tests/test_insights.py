"""Peers, policy, news impact, deals, insiders and delivery (no network)."""
from app.analysis import activity, peers, policy
from app.data_sources import nse


def _days(n, qty=100.0, vol=200.0, close=lambda i: 100.0):
    out, prev = [], None
    for i in range(n):
        c = close(i)
        out.append({"date": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", "close": c, "prev_close": prev or c, "volume": vol,
                    "deliv_qty": qty(i) if callable(qty) else qty, "deliv_pct": 50.0})
        prev = c
    return out


def test_filings_after_the_close_count_for_the_next_session():
    dates = ["2026-12-17", "2026-12-18", "2026-12-21"]
    assert activity.trading_day(dates, "2026-12-17", "13:05") == "2026-12-17"
    assert activity.trading_day(dates, "2026-12-17", "18:14") == "2026-12-18"
    assert activity.trading_day(dates, "2026-12-19", "10:00") == "2026-12-21"   # Saturday
    assert activity.trading_day(dates, "2026-12-21", "16:00") is None           # not traded yet


def test_news_is_matched_to_the_market_adjusted_move():
    days = _days(60, close=lambda i: 100.0 + (i % 2) * 0.5 + (10 if i >= 50 else 0))
    index = {d["date"]: 0.0 for d in days}
    index[days[50]["date"]] = 0.02
    items = [{"title": "Outcome of Board Meeting", "summary": "Financial results", "date": days[50]["date"], "time": "11:00", "kind": "announcement", "source": "NSE filing"},
             {"title": "Trading Window", "summary": "closure", "date": days[50]["date"], "time": "11:00", "kind": "announcement", "source": "NSE filing"},
             {"title": "Acme among 10 stocks to buy", "date": days[50]["date"], "kind": "news", "source": "Mint"}]
    r = activity.news_impact(items, activity.moves(days, index))
    assert [i["title"] for i in r["items"]] == ["Outcome of Board Meeting"] and r["routine_hidden"] == 2
    top = r["items"][0]
    assert top["sharp"] and abs(top["ret"] - top["excess"] - 0.02) < 1e-9
    assert activity._kind("order passed by NCLAT") == "regulatory_legal"


def test_round_trips_and_related_transfers_are_not_counted_as_buying():
    d = lambda who, side, qty, kind="bulk": {"date": "2026-11-02", "type": kind, "client": who, "side": side, "qty": qty, "price": 1000.0, "value_cr": qty * 1000 / 1e7}  # noqa: E731
    v = activity.deal_view([d("QUICK TRADES LLP", "BUY", 1e6), d("QUICK TRADES LLP", "SELL", 1.01e6),
                            d("SCHRODER PACIFIC FUND", "SELL", 5e5), d("SCHRODER EMEG MKTS", "BUY", 5e5),
                            d("BIG MUTUAL FUND", "BUY", 2e6, "block")])
    assert v["bought_cr"] == 200.0 and v["sold_cr"] == 0.0
    assert [b["client"] for b in v["buyers"]] == ["BIG MUTUAL FUND"] and v["total"] == 4


def test_only_open_market_insider_trades_are_added_up():
    t = lambda typ, mode, value, cat="Promoter": {"person": "A", "category": cat, "type": typ, "mode": mode, "instrument": "Equity", "value": value, "to": "2026-12-01", "filed": "2026-12-02"}  # noqa: E731
    v = activity.insider_view([t("Buy", "Market Purchase", 3e7), t("Buy", "ESOP", 9e7), t("Pledge", "Pledge Creation", 9e7), t("Buy", "Off Market", 9e7),
                               t("Sell", "Market Sale", 1e7, "Director")], "2026-10-01")
    assert v["year"] == {"buy_cr": 3.0, "sell_cr": 1.0} and v["promoter"] == {"buy_cr": 3.0, "sell_cr": 0.0}
    assert "No insider trades" in activity.insider_view([], "2026-10-01")["summary"]


def test_insider_xml_is_read_per_person():
    x = '''<in-bse-co:Symbol contextRef="MainI">X</in-bse-co:Symbol>
    <in-bse-co:NameOfThePerson contextRef="Disclosure1">Asha  Rao</in-bse-co:NameOfThePerson>
    <in-bse-co:SecuritiesAcquiredOrDisposedNumberOfSecurity contextRef="Disclosure1" unitRef="s">1500</in-bse-co:SecuritiesAcquiredOrDisposedNumberOfSecurity>
    <in-bse-co:SecuritiesAcquiredOrDisposedTransactionType contextRef="Disclosure1">Buy</in-bse-co:SecuritiesAcquiredOrDisposedTransactionType>
    <in-bse-co:SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding contextRef="Disclosure1">0.0215</in-bse-co:SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding>
    <in-bse-co:NameOfThePerson contextRef="Disclosure2">B Sen</in-bse-co:NameOfThePerson>'''
    a, b = nse.parse_insider_xml(x)
    assert (a["person"], a["qty"], a["type"], a["holding_after_pct"]) == ("Asha Rao", 1500.0, "Buy", 2.15) and b["person"] == "B Sen"


def test_delivery_signal_ignores_one_freak_day():
    assert activity.delivery_view(_days(120, qty=lambda i: 100.0 if i != 40 else 5000.0, close=lambda i: 100.0 + i))["signal"] == "No clear signal"
    assert activity.delivery_view(_days(120, qty=lambda i: 100.0 if i < 100 else 150.0, close=lambda i: 100.0 + i))["signal"] == "Accumulation"
    assert activity.delivery_view(_days(10))["available"] is False


def test_peers_are_the_nearest_in_size_and_compared_to_the_median():
    page = "<h1>Cables Companies</h1><table><tr><th>S.No.</th><th>Company</th><th>CMP Rs.</th><th>P/E</th><th>Mar Cap Rs.Cr.</th><th>NP Qtr Rs.Cr.</th><th>Sales Qtr Rs.Cr.</th><th>ROCE %</th></tr>" + "".join(
        f'<tr><td>{i}.</td><td><a href="/company/{s}/">{s}</a></td><td>10</td><td>{pe}</td><td>{mc}</td><td>10</td><td>100</td><td>{roce}</td></tr>'
        for i, (s, pe, mc, roce) in enumerate([("BIG", 50, "90,000", 10), ("ME", 30, "1,000", 25), ("AA", 20, 900, 20), ("BB", -5, 1200, 15), ("TINY", 9, 1, 5)], 1)) + "</table>"
    info = peers.parse_industry(page)
    me, near = peers.choose(info["rows"], "ME", k=2)
    assert info["industry"] == "Cables" and me["margin"] == 10.0 and [p["symbol"] for p in near] == ["BB", "AA"]
    c = {r["key"]: r for r in peers.compare(me, near, "Cables")}
    assert c["pe"]["median"] == 20 and c["pe"]["verdict"] == "dearer"           # a loss-maker's P/E is left out
    assert c["roce"]["rank"] == 1 and c["roce"]["verdict"] == "better"
    assert "roce" not in {r["key"] for r in peers.compare(me, near, "Private Sector Bank")}


def test_policy_tags_come_from_the_industry_not_the_name():
    assert "solar" not in policy.tags_for("Chemicals | Explosives", "Solar Industries India Ltd")
    assert "tobacco" in policy.tags_for("Diversified FMCG", "ITC Ltd") and "cables" in policy.tags_for("Cables - Electricals")
    titles = [p["title"] for p in policy.standing(["insurance"], "General Insurance | ICICI Lombard")]
    assert titles == ["100% foreign ownership of insurers allowed"]
    for p in policy.POLICIES:
        assert p["source"][1].startswith("https://") and p["effect"] in ("tailwind", "headwind", "mixed") and set(p["tags"]) <= set(policy.TAGS)


def test_headline_effect():
    assert policy.effect_of("Centre imposes anti-dumping duty on Chinese copper cables for 5 yrs") == "tailwind"
    assert policy.effect_of("Govt cuts import duty on mobile parts") == "tailwind"
    assert policy.effect_of("RBI hikes repo rate by 50 bps") == "headwind"
    assert policy.effect_of("Govt may cut GST on cement") == "watch"


def test_missing_narrative_is_written_once_and_saved(monkeypatch):
    from app import pipeline
    from app.db import store
    calls = []
    monkeypatch.setattr(pipeline.committee_mod, "write_narrative", lambda *a: calls.append(1) or {"summary": "S", "bull_thesis": "B", "bear_thesis": "R"})
    parts = ("dataset", "financials", "forecast", "valuation", "multiples", "lenses", "business_quality", "management_quality", "risk", "sentiment")
    run = {"_id": "narrtest", "company_id": "NSE:NARR", "committee": {"summary": "x", "narrative": None}, **{k: {} for k in parts}}
    store["analysis_runs"].delete_one({"_id": "narrtest"})
    store["analysis_runs"].insert_one(run)
    try:
        assert pipeline.ensure_narrative(run)["narrative"]["summary"] == "S"
        assert pipeline.ensure_narrative(run)["summary"] == "x" and len(calls) == 1      # the second request reuses the saved one
        assert store["analysis_runs"].find_one({"_id": "narrtest"})["committee"]["narrative_source"] == "llm"
    finally:
        store["analysis_runs"].delete_one({"_id": "narrtest"})


def test_narrative_never_swaps_scenario_numbers():
    from app.agents.committee import _drop_mixed_up
    g = {"bear": {"sales": .1492, "eps": .0957}, "base": {"sales": .3062, "eps": .3058}, "bull": {"sales": .4163, "eps": .4245}}
    assert _drop_mixed_up("The bear-case scenario forecasts a 30.6% CAGR in sales. Margins are volatile.", g) == "Margins are volatile."
    right = "In the bear case sales grow 14.9% a year, against 30.6% in the base case. ROCE is 31.4%."
    assert _drop_mixed_up(right, g) == right

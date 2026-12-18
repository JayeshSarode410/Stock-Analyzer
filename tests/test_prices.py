"""Latest prices and US per-share figures (no network)."""
import pytest

from app import pipeline
from app.data_sources import market, sec_edgar
from app.normalization import model as norm


class _Res:
    def __init__(self, js=None, text=""):
        self._js, self.text = js, text

    def json(self):
        return self._js

    def provenance(self, *a):
        return {"source": a[0]}


def test_us_history_needs_no_key_and_uses_the_exchange_symbol(monkeypatch):
    urls = []

    def get(url, **kw):
        urls.append(url)
        if "/history" in url:
            return _Res({"data": [{"t": "2026-12-18", "c": 572.1, "a": 572.1}, {"t": "2026-12-17", "c": 566.6, "a": 566.6}]})
        return _Res(text="x:{marketCap:1215896892723,uid:1}")
    monkeypatch.setattr(market.client, "get", get)
    out = market.fetch(type("I", (), {"country": "US", "ticker": "BRK-B"})())
    assert "/BRK.B/" in urls[0] and [r["date"] for r in out["history"]] == ["2026-12-17", "2026-12-18"]
    assert round(out["market_cap"]) == 1215897


def test_quote_is_shared_and_tries_other_indian_series(monkeypatch):
    calls = []

    def get(url, **kw):
        calls.append(url)
        if "series=EQ" in url:
            raise RuntimeError("HTTP 404")
        return _Res({"equityResponse": [{"orderBook": {"lastPrice": 101.5}, "metaData": {"change": 1.5, "pChange": 1.5}, "tradeInfo": {}, "lastUpdateTime": "18-Dec-2026 16:00:00"}]})
    monkeypatch.setattr(market.client, "get", get)
    market._quotes.clear()
    q = market.quote("IN", "ABC&D")
    assert q["price"] == 101.5 and q["time"] == "18 Dec 2026, 16:00 IST" and q["open"] is False and "ABC%26D" in calls[0]
    assert market.quote("IN", "ABC&D") is q and len(calls) == 2
    market._quotes.clear()


def test_fourth_quarter_is_derived_from_the_year():
    annual = {"2026-01-25": {"sales": 100.0, "eps": 4.9}}
    quarterly = {"2025-04-27": {"sales": 20.0, "eps": .76}, "2025-07-27": {"sales": 22.0, "eps": 1.08}, "2025-10-26": {"sales": 25.0, "eps": 1.3}}
    sec_edgar.add_fourth_quarters(annual, quarterly)
    assert quarterly["2026-01-25"] == {"sales": 33.0, "eps": 1.76}
    incomplete = {"2025-07-27": {"sales": 22.0}, "2025-10-26": {"sales": 25.0}}
    sec_edgar.add_fourth_quarters(annual, incomplete)
    assert "2026-01-25" not in incomplete


def test_per_share_figures_follow_the_traded_class():
    ds = {"market": {"shares_out": 1.44}, "annual": {"shares": [1.44], "eps": [45000.0], "net_profit": [64800.0]},
          "quarterly": {"eps": [11000.0], "net_profit": [15840.0]}, "ttm": {"eps": 45000.0}}
    norm.align_us_shares(ds, 1_080_000.0, 500.0)          # 2,160 mn class B equivalents
    assert ds["market"]["shares_out"] == 2160 and ds["annual"]["eps"][0] == pytest.approx(30.0) and ds["ttm"]["eps"] == pytest.approx(30.0)
    none = {"market": {"shares_out": None}, "annual": {"shares": [100.0], "eps": [2.0], "net_profit": [200.0]}, "quarterly": {"eps": []}, "ttm": {}}
    norm.align_us_shares(none, 5050.0, 50.0)
    assert none["market"]["shares_out"] == 101 and none["annual"]["eps"] == [2.0]


def test_reused_company_data_gets_the_latest_price(monkeypatch):
    monkeypatch.setattr(market, "quote", lambda c, t: {"price": 110.0})
    ds = {"company_id": "NSE:X", "market": {"price": 100.0, "market_cap": 1000.0, "pe": 20.0, "pb": 2.0, "dividend_yield": .011}}
    pipeline._update_price(ds, type("I", (), {"country": "IN", "ticker": "X"})())
    m = ds["market"]
    assert (m["price"], round(m["market_cap"]), round(m["pe"], 1), round(m["dividend_yield"], 3)) == (110.0, 1100, 22.0, .01)

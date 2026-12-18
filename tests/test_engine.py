import math

import numpy as np
import pytest

from helpers import dataset
from app.analysis import financials
from app.data_sources.fetcher import Robots
from app.forecasting import engine
from app.research import interpret
from app.util import cagr
from app.valuation import dcf


def test_cagr():
    assert cagr([100, 121], 1) == pytest.approx(0.21)
    assert cagr([100, 110, 121], 2) == pytest.approx(0.10)
    assert cagr([0, 10], 1) is None


def test_diagnostics_growth_matches_construction():
    ds = dataset(g=0.15)
    d = financials.diagnostics(ds)
    assert d["growth"]["sales"]["5y"] == pytest.approx(0.15, abs=1e-9)
    assert d["balance"]["debt_to_equity"] == pytest.approx(200 / ds["annual"]["equity"][-1])


def test_forecast_identities():
    ds = dataset()
    fc = engine.build(ds, financials.diagnostics(ds), {})
    rows = fc["scenarios"]["base"]["rows"]
    for t in range(5):
        assert rows["ebit"][t] == pytest.approx(rows["ebitda"][t] - rows["depreciation"][t])
        assert rows["pbt"][t] == pytest.approx(rows["ebit"][t] - rows["interest"][t] + rows["other_income"][t])
        assert rows["eps"][t] == pytest.approx(rows["pat"][t] / rows["shares"][t])
    # bear < base < bull on revenue
    s = fc["scenarios"]
    assert s["bear"]["rows"]["sales"][-1] < s["base"]["rows"]["sales"][-1] < s["bull"]["rows"]["sales"][-1]


def test_user_override_applies_and_is_labelled():
    ds = dataset()
    fc = engine.build(ds, financials.diagnostics(ds), {"revenue_growth": [0.3] * 5, "ebitda_margin": 0.25})
    assert fc["scenarios"]["base"]["rows"]["sales_growth"] == [0.3] * 5
    assert any(a["source"] == "user" for a in fc["assumptions"])


def test_fcff_value_matches_closed_form_for_flat_company():
    # zero growth, constant margin -> value = EBIT(1-t)/wacc - debt + cash (no reinvestment)
    inp = {"sales0": 1000.0, "debt": 100.0, "cash": 50.0, "sales_to_capital": 2.0, "terminal_growth": 0.0,
           "terminal_roic": 0.12, "shares": 10.0, "tax": 0.25}
    g = np.zeros(10)
    m = np.full(10, 0.2)
    v = dcf.fcff_value(inp, g, m, 0.10, 0.0)
    expected_ev = 1000 * 0.2 * 0.75 / 0.10
    assert v["ev"][0] == pytest.approx(expected_ev, rel=1e-9)
    assert v["per_share"][0] == pytest.approx((expected_ev - 100 + 50) / 10)


def test_reverse_dcf_recovers_growth():
    ds = dataset(price=500.0)
    diag = financials.diagnostics(ds)
    fc = engine.build(ds, diag, {})
    val = dcf.value(ds, diag, fc, {}, mc_runs=200)
    implied = val["reverse_dcf"]["implied_growth_5y"]
    # Feeding the implied growth back must reproduce the price
    inp = val["inputs"]
    gg = np.array([implied] * 5 + [implied + (inp["terminal_growth"] - implied) * (i / 5) for i in range(1, 6)])
    m_now = val["reverse_dcf"]["at_ebit_margin"]
    ps = dcf.fcff_value(inp, gg, np.full(10, m_now), val["cost_of_capital"]["wacc"], inp["terminal_growth"])["per_share"][0]
    assert ps == pytest.approx(500.0, rel=1e-4)


def test_terminal_growth_capped_at_risk_free():
    ds = dataset()
    diag = financials.diagnostics(ds)
    fc = engine.build(ds, diag, {})
    val = dcf.value(ds, diag, fc, {"terminal_growth": 0.2}, mc_runs=100)
    assert val["inputs"]["terminal_growth"] <= val["cost_of_capital"]["risk_free"]


def test_robots_wildcards():
    r = Robots("User-agent: *\nDisallow: /*?q=\nDisallow: /search\nAllow: /search/ok\n")
    assert not r.can_fetch("/api/company/1/chart/?q=Price")
    assert r.can_fetch("/company/TCS/")
    assert not r.can_fetch("/search.json")
    assert r.can_fetch("/search/ok")


def test_interpret_extracts_hypotheses():
    out = interpret("Management expects revenue growth of 18% and EBITDA margin of 14%. New plant may add 40% capacity over three years.")
    keys = {e["assumption"] for e in out["extracted"]}
    assert {"revenue_growth", "ebitda_margin", "capacity_increase"} <= keys
    assert out["label"] == "user hypothesis"
    assert out["suggested_overrides"]["revenue_growth"] == pytest.approx(0.18)
    assert math.isclose(out["suggested_overrides"]["ebitda_margin"], 0.14)


def test_simulation_stays_centred_and_bounded():
    ds = dataset(price=500.0)
    diag = financials.diagnostics(ds)
    fc = engine.build(ds, diag, {})
    fc["ml"]["sigma"] = 0.6                                  # a company with very erratic past sales
    val = dcf.value(ds, diag, fc, {})
    p, base, bull = val["monte_carlo"]["percentiles"], val["intrinsic_value_per_share"], val["scenarios"]["bull"]["per_share"]
    assert p["p50"] == pytest.approx(base, rel=0.06)
    assert p["p10"] < base < p["p90"] < 4 * bull
    h = val["monte_carlo"]["histogram"]
    assert len(h["counts"]) == 30 and sum(h["counts"]) < val["monte_carlo"]["runs"]      # extremes are left off the chart

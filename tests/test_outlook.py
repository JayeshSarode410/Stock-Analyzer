"""Outlook statements and guidance tracked against the quarterly results that followed (no network)."""
from app.analysis import outlook as O
from app.analysis.commentary import _actuals

P = {"fy": 2026, "q": 2, "label": "Q2 FY26"}


def test_parse_reads_metric_direction_and_period():
    o = O.parse_outlook("We expect EBITDA margins to improve from the next quarter as raw material costs ease.", P)
    assert (o["metric"], o["direction"], o["horizon"]) == ("margin", "up", "next quarter") and o["targets"] == [[2026, 3]]
    h2 = O.parse_outlook("We believe demand will recover in the second half of the year.", P)
    assert h2["metric"] == "revenue" and h2["kind"] == "accelerate" and h2["targets"] == [[2026, 3], [2026, 4]]
    yr = O.parse_outlook("We are confident that margins will expand in '26-'27.", P)
    assert yr["horizon"] == "FY27" and yr["targets"][0] == [2027, 1]
    soft = O.parse_outlook("We expect growth to moderate in the coming quarters given the high base.", P)
    assert soft["direction"] == "down" and soft["horizon"] == "next 2 quarters"


def test_parse_skips_untestable_statements():
    assert O.parse_outlook("Revenue grew 18% and margins improved by 120 bps this quarter.", P) is None      # past
    assert O.parse_outlook("We expect the telecom business margins to improve next quarter.", P) is None      # segment
    assert O.parse_outlook("Once the new plant is deployed, margins will expand meaningfully.", P) is None    # conditional, no date
    assert O.parse_outlook("We do not expect margins to improve next quarter.", P) is None                    # negated
    assert O.parse_outlook("We expect gross margins to remain stable next quarter.", P) is None              # gross margin not reported
    assert O.parse_outlook("Revenue will keep growing.", P) is None                                          # no period, trivially true


def _loaded(statements, guidance=()):
    return [{"date": "Nov 2025", "url": "u", "extract": {"period": P, "guidance": list(guidance),
                                                          "outlook": [O.parse_outlook(s, P) for s in statements]}}]


def _act():
    labels = ["Sep 2024", "Dec 2024", "Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026"]
    ds = {"fy_labels": [], "annual": {},
          "quarterly": {"labels": labels,
                        "sales": [100, 110, 120, 105, 115, 125, 130],     # YoY: Q2 FY26 15%, Q3 13.6%, Q4 8.3%
                        "ebitda": [10, 11, 12, 10.5, 11.5, 13.75, 15.6],   # margin: 10%, 11%, 12%
                        "net_profit": [5, 6, 7, 5, 6, 7, 7]}}
    return _actuals(ds)


def test_track_compares_each_later_quarter():
    loaded = _loaded(["We expect EBITDA margins to improve from the next quarter as raw material costs ease.",
                      "We believe demand will recover in the second half of the year."],
                     guidance=[{"metric": "revenue_growth", "scope": "company", "low": 15.0, "high": 18.0, "period_fy": 2026,
                                "horizon": "this_year", "quote": "We expect 15-18% revenue growth for FY26."}])
    out = O.track(loaded, _act())
    by = {r["said"]: r for r in out["statements"]}
    m = by["margins to improve (next quarter)"]
    assert m["baseline"] == 10.0 and m["results"][0]["value"] == 11.0 and m["outcome"] == "borne_out"
    d = by["revenue / demand to improve (second half)"]
    assert [c["verdict"] for c in d["results"]] == ["close", "missed"] and d["outcome"] == "not_borne_out"  # 13.6%, 8.3% vs 15% at the time
    g = [r for r in out["statements"] if r["type"] == "guidance"][0]
    assert [c["verdict"] for c in g["results"]] == ["close", "missed"]          # 13.6% then 8.3% vs 15-18% guided
    assert out["score"] is not None and out["columns"] == ["Q3 FY26", "Q4 FY26"]


def test_track_marks_unreported_quarters_as_awaiting():
    out = O.track(_loaded(["We expect margins to improve next year."]), _act())
    r = out["statements"][0]
    assert r["outcome"] == "awaiting" and all(c["verdict"] == "awaiting" for c in r["results"]) and out["score"] is None

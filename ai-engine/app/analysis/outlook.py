"""Were management's forward statements borne out by the quarterly results that followed?

Two kinds of statement are tracked quarter by quarter:
  * numeric guidance (revenue / profit growth, EBITDA margin) for a fiscal year - each later quarter of that year is
    compared with the guided figure (quarterly YoY growth, quarterly margin);
  * directional outlook ("margins should improve from next quarter", "demand to recover in H2", "growth will moderate")
    - the target quarters are compared with the quarter the statement was made in.

Each later quarter gets a verdict (met / close / missed / better than said), each statement an outcome, and the company
a credibility score plus a bias reading (over-promises / under-promises / balanced).
"""
from __future__ import annotations

import re

from ..util import ok

# ------------------------------------------------------------------------------ extraction

NEG_NEAR = re.compile(r"\b(not|n't|no|unlikely|neither|nor|hardly)\b")
UP = re.compile(r"\b(improv\w*|expan\w*|increas\w*|ris(?:e|ing)|higher|better|recover\w*|pick(?:s|ing)?[- ]up|uptick|"
                r"accelerat\w*|grow(?:s|ing|n)?\b|(?:strong|healthy|robust|double[- ]digit|good) growth|stronger|bounce back|reviv\w*|ramp(?:s|ing)?[- ]up|upward|scale up|"
                r"(?:pressure|headwinds?|weakness)\s+(?:to|will|should)?\s*(?:ease|subside|abate|normali[sz]e))", re.I)
DOWN = re.compile(r"\b(declin\w*|decreas\w*|lower|moderat\w*|soften\w*|compress\w*|contract\w*|dip|drop|fall|"
                  r"subdued|muted|weak\w*|remain under pressure|be under pressure|slow(?:er|down|ing)?|taper\w*)\b", re.I)
FLAT = re.compile(r"\b(stable|stabili[sz]e|stabili[sz]ing|sustain(?:s|ing)?|maintain(?:s|ing)?|remain (?:at|around|in)|similar levels?|same levels?|range[- ]bound|flattish|"
                  r"in the same range|hold (?:on|steady))\b", re.I)
ACCEL = re.compile(r"\b(improv\w*|recover\w*|pick(?:s|ing)?[- ]up|accelerat\w*|better|stronger|bounce back|reviv\w*|uptick)\b", re.I)
METRIC_WORDS = [
    ("margin", re.compile(r"\b(?:ebitda|operating|gross|ebit|op)?\s*margins?\b|\bprofitability\b", re.I)),
    ("profit", re.compile(r"\b(pat|net profit|profits?|earnings|bottom[- ]?line)\b", re.I)),
    ("revenue", re.compile(r"\b(revenues?|sales|top[- ]?line|turnover|demand|volumes?|offtake|growth momentum|growth)\b", re.I)),
]
EXPECT = re.compile(r"\b(expect\w*|anticipat\w*|we (?:see|foresee)|should|will|would|going to|likely|believe|confident|hope\w*|"
                    r"foresee|look(?:ing)? (?:at|for)ward|outlook|guid\w*|estimate\w*|project\w*)\b", re.I)
PASTISH = re.compile(r"\b(was|were|has been|have been|had|grew|declined|improved|reported|stood|recorded|delivered|saw|"
                     r"have seen|witnessed|came in|posted|did)\b", re.I)
ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4}
# product / segment words: a statement about one of these is not a company-wide outlook
SEG_WORDS = re.compile(r"\b(in (?:the )?\w+(?: \w+)? (?:business|segment|vertical|division)|telecom|ac|acs|air[- ]conditioners?|tvs?|"
                       r"led|mobiles?|smartphones?|lighting|appliances?|wires?|cables?|fmeg|epc|refrigerators?|washing machines?|"
                       r"laptops?|it hardware|api|cdmo|evs?|electric vehicles?|e-?bikes?|formulations?|exports?|domestic|international|us market|europe|"
                       r"subsidiar\w*|jv|joint venture|new (?:plant|facility)|this (?:segment|vertical|division|category)|"
                       r"that (?:segment|vertical|business)|the segment|the vertical|the division)\b", re.I)
VAGUE = re.compile(r"\b(would have|could have|gap|difference between|parity|in line|as usual|what(?:ever)? (?:growth|volumes)|depend\w* on|if (?:the|we|there)|subject to|"
                   r"optically|we hope|hopefully)\b", re.I)


def _horizon(s: str, fy: int | None, q: int | None) -> tuple[list[tuple[int, int]], str]:
    """Target quarters [(fy, q)] for a statement made on the call about quarter (fy, q)."""
    if not fy or not q:
        return [], "unknown"
    low = s.lower()

    def after(n):
        out, f, qq = [], fy, q
        for _ in range(n):
            qq += 1
            if qq > 4:
                f, qq = f + 1, 1
            out.append((f, qq))
        return out

    if re.search(r"\b(long[- ]term|medium[- ]term|next (?:two|three|four|five|\d) years|over the years|steady[- ]state|by 20[3-9]\d)\b", low):
        return [], "long_term"
    m = re.search(r"['’](\d{2})\s*(?:[-–]|,)\s*['’]?(\d{2})\b|\b20(\d{2})\s*[-–]\s*(\d{2})\b|\bfy\s?'?(\d{2})\s*[-–]\s*'?(\d{2})\b|"
                  r"\b(\d{2})\s*[-–]\s*(\d{2})\b(?=\s*(?:fiscal|financial year|year)?)", low)
    if m and not re.search(r"\d\s*%|\bbps\b|basis points", low[m.start():m.end() + 6]):
        g = [x for x in m.groups() if x]
        a, b = int(g[0]), int(g[1])
        if b == a + 1 and 20 <= b <= 40:
            tf = 2000 + b  # '26-'27 is FY27
            qs = [(tf, x) for x in (1, 2, 3, 4) if (tf, x) > (fy, q)]
            return (qs, f"FY{b}") if qs else ([], "past year")
    if re.search(r"\b(next|coming|upcoming|following|subsequent) quarter\b|\bq-?o-?q\b|\bquarter[- ]on[- ]quarter\b|"
                 r"\bsequential\w*\b", low):
        return after(1), "next quarter"
    m = re.search(r"\b(?:in |from |by )?(?:the )?(first|second|third|fourth) quarter\b|\bq([1-4])\b(?!\s*fy\s*'?\d)", low)
    if m:
        tq = ORD.get(m.group(1) or "", 0) or int(m.group(2))
        tf = fy if tq > q else fy + 1
        return [(tf, tq)], f"Q{tq} FY{str(tf)[2:]}"
    if re.search(r"\b(first half|h1|front[- ]half)\b", low):
        tf = fy if q < 2 else fy + 1
        qs = [(tf, x) for x in (1, 2) if (tf, x) > (fy, q)]
        return qs, "first half"
    if re.search(r"\b(second half|h2|back[- ]half|latter half)\b", low):
        tf = fy if q < 4 else fy + 1
        qs = [(tf, x) for x in (3, 4) if (tf, x) > (fy, q)]
        return (qs or [(tf + 1, 3), (tf + 1, 4)]), "second half"
    if re.search(r"\bnext (fiscal|year|financial year)\b|\bfy\s?'?(\d{2})\b", low):
        m2 = re.search(r"\bfy\s?'?(\d{2})\b", low)
        tf = 2000 + int(m2.group(1)) if m2 else (fy + 1 if q < 4 else fy + 1)
        if m2 and q == 4 and tf == fy:
            return [], "past year"
        return [(tf, x) for x in (1, 2, 3, 4) if (tf, x) > (fy, q)], f"FY{str(tf)[2:]}"
    if re.search(r"\b(this|current) (fiscal|year|financial year)\b|\b(full|whole)[- ]year\b|\bfor the year\b|\brest of the year\b", low):
        tf = fy + 1 if q == 4 else fy
        return [(tf, x) for x in (1, 2, 3, 4) if (tf, x) > (fy, q)], f"FY{str(tf)[2:]}"
    if re.search(r"\b(coming|next few|next couple of|upcoming) quarters\b|\bgoing forward\b|\bnear[- ]term\b|\bshort[- ]term\b|"
                 r"\bin the coming months\b|\bfrom here on\b", low):
        return after(2), "next 2 quarters"
    return after(2), "near term (no period given)"


def _direction(s: str) -> tuple[str | None, str | None, int]:
    """(direction, kind, position of the verb) - kind 'accelerate' means 'better than now', 'level' means 'positive'."""
    hits = []
    for name, rx in (("up", UP), ("down", DOWN), ("flat", FLAT)):
        for m in rx.finditer(s):
            pre = s[max(0, m.start() - 28):m.start()].lower()
            if NEG_NEAR.search(pre):
                continue
            hits.append((m.start(), name, m.group(0)))
    if not hits:
        return None, None, -1
    hits.sort()
    pos, name, word = hits[0]
    if name == "up" and re.search(r"pressure|headwind|weakness", word, re.I):
        return "up", "accelerate", pos
    kind = "accelerate" if name == "up" and ACCEL.search(word) else "level"
    return name, kind, pos


def _metric(s: str, verb_pos: int) -> str | None:
    best, dist = None, 10 ** 6
    for name, rx in METRIC_WORDS:
        for m in rx.finditer(s):
            d = verb_pos - m.end() if m.end() <= verb_pos else (m.start() - verb_pos) * 1.6
            if 0 <= d < dist and d <= 70:
                best, dist = name, d
    return best


def parse_outlook(s: str, period: dict) -> dict | None:
    """One management sentence -> a checkable directional outlook, or None."""
    if len(s) < 30 or len(s) > 420 or "?" in s or VAGUE.search(s) or SEG_WORDS.search(s):
        return None
    if re.search(r"\bgross margins?\b|\bcontribution margins?\b", s, re.I) and not re.search(r"\b(ebitda|operating) margin", s, re.I):
        return None  # quarterly results don't report gross margin, so it can't be checked
    if not EXPECT.search(s):
        return None
    d, kind, pos = _direction(s)
    if not d:
        return None
    metric = _metric(s, pos)
    if not metric:
        return None
    # mostly a description of the past ("margins improved and we expect..." is kept; "revenue grew 12%" is not)
    if PASTISH.search(s[:pos]) and not re.search(r"\b(expect|will|should|going to|likely|anticipat)", s[:pos], re.I):
        return None
    targets, hz = _horizon(s, period.get("fy"), period.get("q"))
    if not targets:
        return None
    if metric == "revenue" and d == "up" and kind == "level" and re.search(r"\b(improv|better|recover)", s, re.I):
        kind = "accelerate"
    if kind == "level" and d == "up" and metric != "margin" and hz.startswith("near term"):
        return None  # "revenue will grow" with no period is too vague to test
    if hz.startswith("near term") and re.search(r"\b(when|once|as and when|after|until)\b", s[:pos], re.I):
        return None  # "once the plant is deployed, margins will expand" - conditional, no period to test against
    return {"metric": metric, "direction": d, "kind": kind, "targets": [list(t) for t in targets], "horizon": hz,
            "quote": s, "explicit": not hz.startswith("near term")}


def rank_outlook(items: list[dict], k: int = 8) -> list[dict]:
    seen, out = set(), []
    pri = {"margin": 0, "profit": 1, "revenue": 2}
    for it in sorted(items, key=lambda x: (not x["explicit"], pri[x["metric"]], len(x["quote"]))):
        key = (it["metric"], it["direction"], it["horizon"])
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
        if len(out) >= k:
            break
    return out


# ------------------------------------------------------------------------------ quarterly results

def _series(act: dict) -> dict:
    Q = act["Q"]
    idx = {(f, q): i for f, q, i in act["quarters"]}

    def v(key, fq):
        i = idx.get(fq)
        seq = Q.get(key) or []
        return seq[i] if i is not None and i < len(seq) and ok(seq[i]) else None

    out = {}
    for fq in idx:
        s, e, p = v("sales", fq), v("ebitda", fq), v("net_profit", fq)
        prev = (fq[0] - 1, fq[1])
        s0, p0 = v("sales", prev), v("net_profit", prev)
        out[fq] = {
            "revenue": (s / s0 - 1) * 100 if ok(s) and ok(s0) and s0 > 0 else None,
            "margin": e / s * 100 if ok(s) and ok(e) and s > 0 else None,
            "profit": (p / p0 - 1) * 100 if ok(p) and ok(p0) and p0 > 0 else None,
        }
    return out


def _lab(fq) -> str:
    return f"Q{fq[1]} FY{str(fq[0])[2:]}"


def _verdict_numeric(metric: str, lo, hi, val) -> str:
    if metric == "margin":
        if ok(hi) and val > hi + 1.0:
            return "beat"
        return "met" if val >= lo - 0.5 else "close" if val >= lo - 1.5 else "missed"
    top = hi if ok(hi) else lo
    if val > top + max(3.0, 0.25 * abs(top)):
        return "beat"
    return "met" if val >= lo - 0.5 else "close" if val >= lo * 0.75 else "missed"


def _verdict_direction(metric: str, d: str, kind: str, base, val) -> str:
    tol = {"margin": 0.3, "revenue": 1.5, "profit": 4.0}[metric]
    if d == "flat":
        band = {"margin": 1.0, "revenue": 5.0, "profit": 10.0}[metric]
        delta = val - base
        return "met" if abs(delta) <= band else "beat" if delta > 0 else "close" if abs(delta) <= 2 * band else "missed"
    if metric != "margin" and d == "up" and kind == "level":
        # "revenue will grow": positive YoY growth is enough
        return "met" if val > 0 else "close" if val > -3 else "missed"
    delta = val - base
    if d == "up":
        return "met" if delta > tol else "close" if delta >= -tol else "missed"
    # d == "down": a warning of weaker numbers
    return "met" if delta < -tol else "close" if delta <= tol else "beat"


STATEMENT_SCORE = {"met": 1.0, "beat": 1.0, "close": 0.5, "missed": 0.0}
OUTCOME_LABEL = {"borne_out": "Borne out", "mixed": "Mixed", "not_borne_out": "Not borne out", "awaiting": "Awaiting results",
                 "beat": "Results better than said"}


def track(loaded: list[dict], act: dict) -> dict:
    """Every company-wide guidance figure and outlook statement against each later quarter's reported results."""
    series = _series(act)
    if not series:
        return {"available": False, "statements": [], "columns": [], "reason": "no quarterly results available"}
    latest = max(series)
    rows = []
    for doc in loaded:
        ex = doc["extract"]
        per = ex["period"]
        call_fq = (per.get("fy"), per.get("q"))
        if not all(call_fq):
            continue
        base = series.get(call_fq) or {}
        items = []
        for g in ex.get("guidance") or []:
            mm = {"revenue_growth": "revenue", "pat_growth": "profit", "ebitda_margin": "margin"}.get(g["metric"])
            if not mm or g["scope"] != "company" or not ok(g.get("low")) or not g.get("period_fy") or g["horizon"] == "long_term":
                continue
            if mm == "margin" and ok(base.get("margin")) and abs((g["low"] + (g.get("high") or g["low"])) / 2 - base["margin"]) > 4:
                continue  # a 'company' margin target far from the actual margin is a segment target (e.g. FMEG 8-10%)
            targets = [(g["period_fy"], x) for x in (1, 2, 3, 4) if (g["period_fy"], x) > call_fq]
            if targets:
                items.append({"kind": "guidance", "metric": mm, "low": g["low"], "high": g.get("high"), "targets": targets,
                              "horizon": f"FY{str(g['period_fy'])[2:]}", "quote": g["quote"], "speaker": g.get("speaker")})
        for o in ex.get("outlook") or []:
            items.append({"kind": "outlook", "metric": o["metric"], "direction": o["direction"], "dkind": o["kind"],
                          "targets": [tuple(t) for t in o["targets"]], "horizon": o["horizon"], "quote": o["quote"],
                          "speaker": o.get("speaker")})
        for it in items:
            b = base.get(it["metric"])
            if it["kind"] == "outlook" and not ok(b) and not (it["metric"] != "margin" and it["direction"] == "up" and it["dkind"] == "level"):
                continue  # needs the starting point to judge 'better' / 'lower'
            cells = []
            for fq in it["targets"]:
                val = (series.get(fq) or {}).get(it["metric"])
                if fq > latest or not ok(val):
                    cells.append({"quarter": _lab(fq), "value": None, "verdict": "awaiting" if fq > latest else "no data"})
                    continue
                v = _verdict_numeric(it["metric"], it["low"], it["high"], val) if it["kind"] == "guidance" else \
                    _verdict_direction(it["metric"], it["direction"], it["dkind"], b, val)
                cells.append({"quarter": _lab(fq), "value": round(val, 1), "verdict": v})
            judged = [c for c in cells if c["verdict"] in STATEMENT_SCORE]
            if judged:
                sc = sum(STATEMENT_SCORE[c["verdict"]] for c in judged) / len(judged)
                beats = sum(1 for c in judged if c["verdict"] == "beat")
                outcome = ("beat" if beats == len(judged) and it.get("direction") != "flat" else
                           "borne_out" if sc >= 0.75 else "mixed" if sc >= 0.4 else "not_borne_out")
            else:
                sc, outcome = None, "awaiting"
            said = _said_text(it)
            rows.append({"said_in": per["label"], "said_on": doc.get("date"), "type": it["kind"], "metric": it["metric"],
                         "said": said, "horizon": it["horizon"], "quote": it["quote"], "speaker": it.get("speaker"),
                         "baseline": round(b, 1) if ok(b) else None, "baseline_quarter": _lab(call_fq),
                         "results": cells, "outcome": outcome, "score": round(sc, 2) if sc is not None else None,
                         "optimistic": it["kind"] == "guidance" or it.get("direction") == "up"})
    _dedupe(rows)
    return _summarise(rows, latest)


def _said_text(it: dict) -> str:
    unit = {"margin": "EBITDA margin", "revenue": "revenue growth (YoY)", "profit": "profit growth (YoY)"}[it["metric"]]
    if it["kind"] == "guidance":
        rng = f"{it['low']:g}%" if not ok(it.get("high")) or it["high"] == it["low"] else f"{it['low']:g}-{it['high']:g}%"
        return f"{unit} of {rng} for {it['horizon']}"
    word = {"margin": "margins", "revenue": "revenue / demand", "profit": "profits"}[it["metric"]]
    if it["direction"] == "flat":
        return f"{word} to stay stable ({it['horizon']})"
    if it["direction"] == "down":
        return f"{word} to soften ({it['horizon']})"
    if it["dkind"] == "level" and it["metric"] != "margin":
        return f"{word} to keep growing ({it['horizon']})"
    return f"{word} to improve ({it['horizon']})"


def _dedupe(rows: list[dict]) -> None:
    seen = set()
    for r in list(rows):
        key = (r["said_in"], r["metric"], r["said"])
        if key in seen:
            rows.remove(r)
        seen.add(key)


def _summarise(rows: list[dict], latest) -> dict:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    judged = [r for r in rows if r["score"] is not None]
    misses = sum(1 for r in judged if r["optimistic"] and r["outcome"] == "not_borne_out")
    beats = sum(1 for r in judged if r["outcome"] == "beat" or any(c["verdict"] == "beat" for c in r["results"]))
    if len(judged) >= 3 and misses >= 2 and misses > 2 * beats:
        bias = "over-promises: results often fell short of what management said"
    elif len(judged) >= 3 and beats >= 2 and beats > 2 * misses:
        bias = "conservative: results often came in better than management said"
    elif len(judged) >= 3:
        bias = "balanced: no consistent over- or under-statement"
    else:
        bias = None
    score = rating = None
    if len(judged) >= 2:
        prior, k = 0.6, 2.0
        score = round(100 * (sum(r["score"] for r in judged) + prior * k) / (len(judged) + k), 1)
        rating = ("credible" if score >= 70 else "mostly credible" if score >= 55 else "mixed" if score >= 40
                  else "over-optimistic")
    cols = sorted({c["quarter"] for r in rows for c in r["results"]},
                  key=lambda x: (int(x.split("FY")[1]), int(x[1])))
    order = {"not_borne_out": 0, "mixed": 1, "borne_out": 2, "beat": 3, "awaiting": 4}
    rows.sort(key=lambda r: (order.get(r["outcome"], 5), r["said_in"]))
    return {"available": bool(rows), "statements": rows, "columns": cols, "counts": counts, "judged": len(judged),
            "score": score, "rating": rating, "bias": bias, "latest_results": _lab(latest), "labels": OUTCOME_LABEL,
            "method": ("Each statement is compared with the quarterly results reported after the call (Screener quarterly "
                       "figures): revenue and profit as year-on-year growth, EBITDA margin as reported. Guidance for a "
                       "year is compared with each quarter of that year; 'improve' / 'soften' statements with the quarter "
                       "the statement was made in.")}

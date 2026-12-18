"""Quarterly earnings-call commentary analysis and the management "said vs did" (execution) check.

For Indian companies Screener lists the earnings-call transcripts filed with the exchanges (BSE PDFs). For the
latest COMMENTARY_QUARTERS calls this module:

  * separates management's words from the moderator's and analysts' (speaker turns),
  * measures management tone, the topics they spent time on, what changed quarter to quarter and what analysts
    pressed on,
  * extracts forward-looking statements - numeric guidance (revenue / profit growth, EBITDA margin,
    working-capital days, debt-free targets) and dated commitments (plants, launches, JVs, approvals),
  * checks old guidance against what was later reported (Screener annual and quarterly numbers) and checks dated
    commitments against what management said on later calls.

Everything is deterministic and keeps the exact quote it came from. When a local/remote LLM is available and the
caller allows it, the LLM adds a plain-English summary of the latest call and a verdict on qualitative commitments;
both are cached per transcript so a re-run is instant. Numbers are never produced by the LLM.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime

from ..db import now_iso, store
from ..util import mean, ok, slope
from . import outlook as outlook_mod

log = logging.getLogger("commentary")

EXTRACT_VERSION = "c9"
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

# ------------------------------------------------------------------------------ lexicons

TONE_POS = ["strong", "robust", "healthy", "record", "momentum", "confident", "encouraging", "improv", "tailwind",
            "outperform", "ahead of", "gaining share", "market share gain", "all-time high", "highest ever", "buoyant",
            "resilient", "sustained", "accelerat", "upbeat", "optimistic", "on track", "well-positioned", "well positioned",
            "best-ever", "best ever", "double-digit growth", "margin expansion", "deleverag"]
TONE_NEG = ["challenging", "challenge", "headwind", "pressure", "slowdown", "subdued", "weak", "muted", "uncertain",
            "volatil", "delay", "declin", "soft", "inflation", "competitive intensity", "de-growth", "degrowth",
            "disappoint", "cautious", "sluggish", "contraction", "moderat", "stress", "disruption", "lower than expected",
            "below expectation", "loss", "impairment", "write-off", "attrition", "tepid", "sluggish", "drag"]
HEDGE_RX = re.compile(r"\b(probably|maybe|perhaps|difficult to|hard to|not sure)\b", re.I)
HEDGES = ["difficult to predict", "too early", "can't comment", "cannot comment", "hard to say", "wait and watch",
          "not in a position", "visibility is low", "limited visibility", "don't give guidance", "do not give guidance",
          "won't be able to", "difficult to say"]

THEMES = {
    "Demand & growth": r"\bdemand|volume growth|offtake|consumption|order inflow|enquir",
    "Margins & profitability": r"\bmargin|profitab|ebitda|operating leverage",
    "Pricing": r"\bpric(e|ing) (hike|increase|cut|action)|realisation|realization|price increase|price cut",
    "Raw materials & costs": r"raw material|commodit|input cost|copper|steel|crude|freight|cost inflation",
    "Capex & capacity": r"\bcapex|capacity|plant|greenfield|brownfield|commission|utili[sz]ation|expansion",
    "Order book & pipeline": r"order ?book|order backlog|pipeline|order inflow|l1 position",
    "Exports & global": r"\bexport|international|overseas|global|tariff|us market|europe",
    "New products & launches": r"\blaunch|new product|portfolio|innovation|r&d|pipeline of products",
    "Working capital & cash": r"working capital|receivable|inventory|cash flow|free cash|collection",
    "Debt & funding": r"\bdebt|borrowing|leverage|fund ?rais|qip|interest cost",
    "Competition": r"competit|market share|new entrant|pricing pressure",
    "Regulation & policy": r"regulat|government|policy|pli\b|subsid|gst|approval|usfda|rbi|sebi",
    "M&A, JVs & partnerships": r"acqui|merger|joint venture|\bjv\b|partnership|tie-up|stake",
    "Guidance & outlook": r"guidance|outlook|target|going forward|next year|medium term|long term",
}

FORWARD = re.compile(r"\b(expect\w*|guid\w*|target\w*|aim\w*|aspir\w*|plan(?:s|ning)? to|we will|we'll|we shall|should be able|"
                     r"look(?:ing)? to|envisag\w*|anticipat\w*|outlook|going forward|confident of|confident that|on track to|"
                     r"committed to|endeavou?r|intend\w*|would be able|we see .{0,30} (?:reach|achiev))\b", re.I)
SEGMENT = re.compile(r"\b(segment|business(?:es)?|division|vertical|categor(?:y|ies)|portfolio|export|exports|domestic|"
                     r"international|subsidiar\w*|jv|joint venture|brand|product line|in the .{1,25} space|plant|unit|"
                     r"geograph\w*|region|channel|retail|b2b|b2c|wholesale|piece|scheme|contract|project|orders?)\b", re.I)
COMPANY_WIDE = re.compile(r"\b(overall|consolidated|company level|company-level|for the company|at the company|"
                          r"for the (?:full )?year|full[- ]year|for fy|whole year|total revenue|topline|top line)\b", re.I)
DONE = re.compile(r"\b(commenced|commissioned|completed|launched|operational|went live|got the approval|got approval|"
                  r"received (?:the )?approval|has been approved|in production|inaugurated|started (?:commercial )?production|"
                  r"started operations|closed the (?:deal|acquisition)|became operational|is now live|ramped up|achieved)\b", re.I)
# verbs that make a sentence a promise (nouns like 'in line with our guidance' are reports, not promises)
PROMISE = re.compile(r"\b(expect\w*|target(?:ing)?|aim(?:ing)? to|plan(?:s|ning)? to|we will|we'll|we shall|should be able|"
                     r"intend\w*|on track to|aspir\w*|look(?:ing)? to|are going to|will be (?:commission|complet|launch|operational))", re.I)
PAST = re.compile(r"\b(was|were|incurred|stood|reported|grew|recorded|has been|have been|we did|we had)\b", re.I)
GENERIC = set("project company india indian business quarter crore crores billion million revenue revenues margin margins growth "
              "demand market industry overall total year years fiscal guidance number numbers investors investor "
              "manufacturing capacity capacities facility facilities production plant plants units customer customers "
              "operations expand expanded expansion healthy robust strong order orders healthy current scale".split())
LATE = re.compile(r"\b(delay\w*|deferred|postponed|pushed (?:out|back)|slower than|behind schedule|yet to|not yet|"
                  r"revised (?:down|downward)|lower than (?:expected|guided|anticipated)|shortfall|missed|could not|"
                  r"couldn't|did not materiali[sz]e|taking longer|spill ?over)\b", re.I)
DATED = re.compile(r"\b(by (?:the )?(?:end of )?(?:q[1-4]|h[12]|fy|march|june|september|december|next year|this year)|"
                   r"in (?:q[1-4]|h[12]|the next \w+ (?:months|quarters))|next (?:quarter|year|fiscal)|this (?:year|fiscal)|"
                   r"current (?:year|fiscal|financial year)|within \w+ (?:months|quarters)|fy ?'?\d{2}|'\d{2}-'\d{2}|"
                   r"20\d{2}-\d{2}|over the next \w+ years|medium term|in the coming)\b", re.I)
CONCRETE = re.compile(r"\b(commission\w*|commence\w*|launch\w*|start (?:production|operations|commercial)|complete\w*|"
                      r"operational|plant|capacity|capex|approval|acquisition|merger|demerger|listing|ramp|order|"
                      r"debt[- ]free|payout|dividend|market share|units|crore|billion|million|tonnes|mw|gw|stores|outlets)\b", re.I)
STOP = set("""the and for with that this from have has had will would should could which their there they them then than
were been being into over under about after before during while where when what your ours ours our also just very
more most less such only some any each other these those year years quarter quarters fiscal financial expect expected
expecting going forward guidance target targeting around approximately roughly basis point points percent growth
company business segment will be able look looking time next current number numbers level levels sir madam thank
thanks question answer yes well like think know mean right okay""".split())

NUM = r"(\d{1,3}(?:\.\d{1,2})?)"
RANGE = re.compile(NUM + r"\s*(?:%|percent|per cent)?\s*(?:-|–|—|to)\s*" + NUM + r"\s*(?:%|percent|per cent)", re.I)
SINGLE = re.compile(NUM + r"\s*(?:%|percent|per cent)", re.I)
WORDY = [  # spoken guidance without digits
    (re.compile(r"\blow double[- ]digit", re.I), 10, 13), (re.compile(r"\bmid double[- ]digit", re.I), 14, 16),
    (re.compile(r"\bhigh double[- ]digit", re.I), 17, 19), (re.compile(r"\bdouble[- ]digit", re.I), 10, None),
    (re.compile(r"\blow teens", re.I), 11, 13), (re.compile(r"\bmid[- ]teens", re.I), 14, 16),
    (re.compile(r"\bhigh teens", re.I), 17, 19), (re.compile(r"\bhigh single[- ]digit", re.I), 7, 9),
    (re.compile(r"\bmid single[- ]digit", re.I), 4, 6), (re.compile(r"\blow single[- ]digit", re.I), 1, 3),
]


# ------------------------------------------------------------------------------ text handling

def _fy_of(year: int, month: int) -> int:
    """Indian fiscal year (ending March) that a calendar month falls in."""
    return year + 1 if month >= 4 else year


def _quarter_label(label: str) -> tuple[int, int] | None:
    """'Jun 2025' (quarter-end label) -> (FY2026, Q1)."""
    m = re.match(r"([A-Za-z]{3})\w*\s+(\d{4})", label or "")
    if not m or m.group(1).lower() not in MONTHS:
        return None
    mo, yr = MONTHS[m.group(1).lower()], int(m.group(2))
    return _fy_of(yr, mo), {6: 1, 9: 2, 12: 3, 3: 4}.get(mo, (mo - 4) // 3 % 4 + 1)


def _call_period(doc_date: str, text: str) -> dict:
    """Which quarter a call discusses and which fiscal year management calls 'current'."""
    m = re.search(r"\bQ([1-4])\s*[-' ]?\s*(?:FY|F\.Y\.|fiscal)\s*'?\s*(\d{2,4})\b", text[:6000], re.I)
    if m:
        q, fy = int(m.group(1)), int(m.group(2))
        fy = fy + 2000 if fy < 100 else fy
    else:
        mm = re.match(r"([A-Za-z]{3})\w*\s+(\d{4})", doc_date or "")
        if not mm:
            return {"label": doc_date, "fy": None, "q": None, "current_fy": None}
        mo, yr = MONTHS.get(mm.group(1).lower(), 1), int(mm.group(2))
        # calls happen 3-8 weeks after quarter end
        q = {1: 3, 2: 3, 3: 3, 4: 4, 5: 4, 6: 4, 7: 1, 8: 1, 9: 1, 10: 2, 11: 2, 12: 2}[mo]
        fy = _fy_of(yr, mo) if q != 4 else yr
    return {"label": f"Q{q} FY{str(fy)[2:]}", "fy": fy, "q": q, "current_fy": fy + 1 if q == 4 else fy}


def _clean_lines(text: str) -> list[str]:
    lines = [ln.strip() for ln in text.replace("\r", "").split("\n")]
    counts: dict[str, int] = {}
    for ln in lines:
        if 0 < len(ln) < 90:
            counts[ln] = counts.get(ln, 0) + 1
    out = []
    for ln in lines:
        if not ln or re.fullmatch(r"(page\s*)?\d+(\s*(of|/)\s*\d+)?", ln, re.I):
            continue
        # repeated short lines are page headers/footers - except speaker labels ('Moderator:', 'Name:')
        if counts.get(ln, 0) >= 4 and not re.search(r"[:：]\s*$", ln):
            continue
        out.append(ln)
    return out


HEADING_WORDS = set("""appliances appliance tv tvs phones phone mobile mobiles lighting electronics refrigerators refrigerator
business businesses segment segments division divisions revenue revenues highlights outlook overview performance consolidated
standalone financial financials update updates products product solutions exports export wires cables fmeg epc operations
operational quarter results key summary strategy guidance capex margins margin profitability balance sheet cash flow
industry market demand outlook order orders book pharma api formulations retail wholesale b2b b2c it services software
hardware components devices modules auto automotive tyres tyre steel cement power energy solar telecom
infrastructure realty real estate housing banking insurance lending deposits loans assets""".split())
SPEAKER = re.compile(r"^((?:Mr\.?|Ms\.?|Mrs\.?|Dr\.?)?\s*[A-Z][A-Za-z.'’\-]*(?:\s+[A-Z][A-Za-z.'’\-]*){0,4})\s*[:：]\s*(.*)$")


def _turns(text: str) -> tuple[list[dict], list[str]]:
    """Split a transcript into speaker turns tagged management / analyst / moderator."""
    lines = _clean_lines(text)
    start = next((i for i, ln in enumerate(lines) if re.match(r"^moderator\s*[:：]", ln, re.I)), 0)
    lines = lines[start:]
    # a label is a speaker if it is the moderator, recurs as a label, or the moderator introduces that name;
    # one-off labels such as 'Lighting:' or 'Refrigerators:' are section headings inside someone's remarks
    labels: dict[str, int] = {}
    for ln in lines:
        m = SPEAKER.match(ln)
        if m:
            labels[m.group(1).strip()] = labels.get(m.group(1).strip(), 0) + 1
    mod_text = " ".join(ln for ln in lines if not SPEAKER.match(ln) or SPEAKER.match(ln).group(1).lower().startswith("moderator")).lower()

    def is_speaker(label: str) -> bool:
        low = label.lower()
        if low.startswith(("moderator", "operator")):
            return True
        if re.match(r"^(note|disclaimer|source|q[1-4]|fy\d*|at|in|for|the|our|we)\b", low):
            return False
        name = re.sub(r"^(mr|ms|mrs|dr)\.?\s*", "", low).strip()
        if set(name.split()) & HEADING_WORDS or re.search(r"\b[A-Z]{2,4}s?\b", label.replace("Mr", "").replace("Ms", "")):
            return False  # 'Home Appliances:', 'LED TV:', 'Mobile Phones:' are section headings
        return labels.get(label, 0) >= 2 or (len(name.split()) >= 2 and name.split()[-1] in mod_text)

    turns, cur = [], None
    for ln in lines:
        m = SPEAKER.match(ln)
        if m and len(m.group(1).split()) <= 5 and is_speaker(m.group(1).strip()):
            cur = {"speaker": m.group(1).strip(), "text": m.group(2)}
            turns.append(cur)
        elif cur is not None:
            cur["text"] += (" " if not cur["text"].endswith("-") else "") + ln
        else:
            cur = {"speaker": "Opening", "text": ln}
            turns.append(cur)
    # analysts are matched on their full name: first-name matching mixed up an analyst 'Amit S.' with the MD 'Amit S.'
    analysts: list[list[str]] = []
    for t in turns:
        if t["speaker"].lower().startswith("moderator"):
            for m in re.finditer(r"(?:line of|question (?:is |comes )?(?:from|by)|questions? (?:from|by)|is by|next we have|we have|"
                                 r"next is|go to)\s+(?:the line of\s+)?(?:Mr\.?|Ms\.?|Mrs\.?|Dr\.?)?\s*"
                                 r"([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z.]+){0,2})", t["text"]):
                toks = [w.lower().strip(".") for w in m.group(1).split() if w.lower() not in ("from", "of", "with")]
                if toks:
                    analysts.append(toks)

    def is_analyst(sp: str) -> bool:
        toks = re.sub(r"^(mr|ms|mrs|dr)\.?\s*", "", sp.lower()).replace(".", " ").split()
        if not toks:
            return False
        for a in analysts:
            if len(toks) == 1 or len(a) == 1:
                if toks[0] == a[0] and len(toks) == len(a):
                    return True
            elif toks[0] == a[0] and toks[-1] == a[-1] or toks[-1] == a[-1] and toks[0][0] == a[0][0]:
                return True
        return False

    for t in turns:
        sp = t["speaker"].lower()
        if sp.startswith("moderator") or sp.startswith("operator"):
            t["role"] = "moderator"
        elif is_analyst(t["speaker"]) or sp in ("participant", "analyst", "questioner", "unidentified participant"):
            t["role"] = "analyst"
        else:
            t["role"] = "management"
    # speakers who mostly ask questions are analysts even when the moderator's introduction was not parsed
    by_sp: dict[str, list[dict]] = {}
    for t in turns:
        by_sp.setdefault(t["speaker"], []).append(t)
    asks = re.compile(r"^\W*(?:(?:hi|hello|good (?:morning|afternoon|evening)|thank you|thanks)\b.{0,80})?"
                      r"(?:congratulations|my (?:first |second |next |last )?question|i have (?:two|a couple of|one|a few) questions?|"
                      r"just (?:wanted|want) to (?:understand|check|ask)|could you|can you|wanted to ask|"
                      r"thank you for the opportunity|thanks for the opportunity|a (?:quick )?follow[- ]up)", re.I)
    for sp, ts in by_sp.items():
        if ts[0]["role"] == "management" and len(ts) >= 2:
            q = sum(1 for t in ts if t["text"].rstrip().endswith("?") or asks.search(t["text"][:220]))
            if q / len(ts) >= 0.5:
                for t in ts:
                    t["role"] = "analyst"
    mgmt = sorted({t["speaker"] for t in turns if t["role"] == "management" and t["speaker"] != "Opening"})
    return turns, mgmt


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z₹\"'(])", text)
    return [p.strip() for p in parts if 25 <= len(p.strip()) <= 600]


def _count(terms: list[str], low: str) -> int:
    return sum(low.count(t) for t in terms)


def _stem(w: str) -> str:
    """Crude stemming so 'commissioned' / 'commissioning' match 'commission'."""
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _keys(sentence: str) -> list[str]:
    """Salient words for matching a commitment with later updates (proper nouns weigh most)."""
    words = re.findall(r"[A-Za-z][A-Za-z\-]{3,}", sentence)
    proper = [w.lower() for w in words[1:] if w[0].isupper() and w.lower() not in STOP and w.lower() not in GENERIC]
    common = [w.lower() for w in words if w.lower() not in STOP and w.lower() not in GENERIC and len(w) >= 5]
    seen, out = set(), []
    for w in proper + common:
        w = _stem(w)
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[:8]


# ------------------------------------------------------------------------------ guidance parsing

def _period(sentence: str, current_fy: int | None) -> tuple[int | None, str]:
    s = sentence.lower()
    m = re.search(r"\bfy\s?'?(\d{2}|\d{4})\b|\bfiscal\s?'?(\d{2})\b|'(\d{2})-'?(\d{2})\b|\b20(\d{2})-(\d{2})\b", s)
    if m:
        g = [x for x in m.groups() if x]
        y = int(g[-1])
        y = y + 2000 if y < 100 else y
        if current_fy and y > current_fy + 1:
            return y, "long_term"
        return y, "this_year" if current_fy and y <= current_fy else "next_year"
    if re.search(r"\b(current|this) (fiscal|year|financial year)\b|\bfor the (full )?year\b|\bfull[- ]year\b", s):
        return current_fy, "this_year"
    if re.search(r"\bnext (fiscal|year|financial year)\b", s):
        return (current_fy + 1) if current_fy else None, "next_year"
    if re.search(r"\b(next|coming) (two|three|four|five|\d) years\b|\bmedium[- ]term\b|\blong(?:er)?[- ]term\b|\bsteady[- ]state\b|"
                 r"\bsustainabl\w+\b|\bby 20[3-9]\d\b", s):
        return None, "long_term"
    return current_fy, "unspecified"


def _numbers(sentence: str, after: int = 0) -> tuple[float | None, float | None]:
    tail = sentence[after:]
    m = RANGE.search(tail)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return min(a, b), max(a, b)
    m = SINGLE.search(tail)
    if m:
        v = float(m.group(1))
        plus = re.match(r"\s*(?:\+|plus|and above|or more)", tail[m.end():m.end() + 12], re.I)
        return v, (None if plus else v)
    for rx, lo, hi in WORDY:
        if rx.search(tail):
            return float(lo), (float(hi) if hi is not None else None)
    return None, None


METRICS = [
    ("ebitda_margin", re.compile(r"\b(ebitda|operating|op|ebit)\s+margins?\b|\bmargins?\b.{0,40}\b(ebitda|operating)\b", re.I)),
    ("revenue_growth", re.compile(r"\b(revenue|sales|top[- ]?line|turnover|income from operations)\b.{0,60}\b(grow\w*|increase|cagr|jump|rise)\b|"
                                  r"\b(grow\w*|increase)\b.{0,40}\b(revenue|sales|top[- ]?line|turnover)\b", re.I)),
    ("pat_growth", re.compile(r"\b(pat|net profit|profit after tax|earnings|bottom[- ]?line|eps)\b.{0,50}\b(grow\w*|increase|cagr)\b|"
                              r"\b(grow\w*)\b.{0,30}\b(pat|net profit|bottom[- ]?line|earnings)\b", re.I)),
]


def _is_segment(sentence: str, segments: set[str], context: str = "") -> bool:
    if COMPANY_WIDE.search(sentence):
        return False
    low = sentence.lower()
    if SEGMENT.search(sentence) or any(n in low for n in segments):
        return True
    # 'We expect margins of 8-10% by FY30.' right after a sentence about the FMEG business is about FMEG
    c = context.lower()
    return bool(context) and (bool(SEGMENT.search(context)) or any(n in c for n in segments))


SEG_NAME = re.compile(r"\b((?:[A-Z][A-Za-z&\-]*|[A-Z&]{2,})(?:\s+(?:and|&)\s+[A-Za-z]+)?)\s+(?:business|segment|division|vertical)s?\b")
SEG_SKIP = {"our", "the", "this", "that", "overall", "core", "total", "new", "existing", "entire", "whole", "same", "every",
            "each", "other", "all", "your", "their", "its", "and", "in", "on", "for", "of", "a", "an", "b2b", "b2c"}


def _segment_names(text: str) -> set[str]:
    names = set()
    for m in SEG_NAME.finditer(text):
        n = m.group(1).strip()
        if n.lower() not in SEG_SKIP and len(n) >= 2:
            names.add(n.lower())
    return names


def _parse_commitment(sentence: str, current_fy: int | None, segments: set[str] | None = None, context: str = "") -> dict | None:
    if re.search(r"\b(unlikely|not likely|won't|will not|would not|cannot|can't|not be (?:able|maintained|sustain\w*))\b", sentence, re.I):
        return None  # "the 22% margin is unlikely to be maintained" is not guidance of 22%
    low = sentence.lower()
    segments = segments or set()
    for metric, rx in METRICS:
        m = rx.search(sentence)
        if not m:
            continue
        lo, hi = _numbers(sentence, max(0, m.start() - 40))
        if lo is None:
            continue
        if metric == "ebitda_margin" and lo > 60 or metric != "ebitda_margin" and lo > 150:
            continue
        fy, horizon = _period(sentence, current_fy)
        segment = _is_segment(sentence, segments, context)
        return {"metric": metric, "low": lo, "high": hi, "unit": "%", "period_fy": fy, "horizon": horizon,
                "scope": "segment" if segment else "company"}
    m = re.search(r"working capital.{0,60}?(\d{2,3})\s*(?:-|–|to)\s*(\d{2,3})\s*days|working capital.{0,60}?(\d{2,3})\s*days", low)
    if m:
        a = [int(x) for x in m.groups() if x]
        fy, horizon = _period(sentence, current_fy)
        return {"metric": "wc_days", "low": float(min(a)), "high": float(max(a)), "unit": "days", "period_fy": fy,
                "horizon": horizon, "scope": "segment" if _is_segment(sentence, segments, context) else "company"}
    if re.search(r"\b(net[- ]?debt[- ]free|debt[- ]free|zero (net )?debt)\b", low):
        fy, horizon = _period(sentence, current_fy)
        return {"metric": "debt_free", "low": None, "high": None, "unit": "", "period_fy": fy, "horizon": horizon,
                "scope": "company"}
    return None


# ------------------------------------------------------------------------------ per-transcript extraction

def extract(text: str, doc_date: str) -> dict:
    """Everything the analysis needs from one transcript (small enough to cache)."""
    period = _call_period(doc_date, text)
    turns, mgmt = _turns(text)
    m_sents, a_sents, opening, prev_of = [], [], [], {}
    seen_analyst = False
    for t in turns:
        ss = _sentences(t["text"])
        if t["role"] == "analyst":
            seen_analyst = True
            a_sents += ss
        elif t["role"] == "management":
            for j, s in enumerate(ss):
                prev_of[s] = ss[j - 1] if j else ""
            m_sents += [(s, t["speaker"]) for s in ss]
            if not seen_analyst:
                opening += ss
    segments = _segment_names(" ".join(s for s, _ in m_sents))
    blob = " ".join(s for s, _ in m_sents).lower()
    pos, neg, hedge = _count(TONE_POS, blob), _count(TONE_NEG, blob), _count(HEDGES, blob)
    tone = round(100 * (pos - neg) / (pos + neg), 1) if pos + neg >= 5 else None
    themes = {k: len(re.findall(v, blob)) for k, v in THEMES.items()}
    a_blob = " ".join(a_sents).lower()
    a_themes = {k: len(re.findall(v, a_blob)) for k, v in THEMES.items()}

    highlights = []
    for s in opening:
        if re.search(r"\d", s) and re.search(r"\b(grew|growth|increase|rose|up|declin|reported|record|stood at|achieved|"
                                             r"delivered|crossed|highest|ebitda|revenue|profit|margin)\w*", s, re.I):
            highlights.append(s)
    concerns = [s for s, _ in m_sents if _count(TONE_NEG, s.lower()) >= 1 and not FORWARD.search(s)
                and re.search(r"\b(we|our|the company|demand|margin|cost|pressure)\b", s, re.I)]

    guidance, commitments, updates, outlook_items = [], [], [], []
    for s, sp in m_sents:
        fw = FORWARD.search(s)
        if not fw or not _parse_commitment(s, period["current_fy"], segments, prev_of.get(s, "")):
            o = outlook_mod.parse_outlook(s, period)
            if o and not _is_segment(s, segments):
                outlook_items.append({**o, "speaker": sp})
        if fw:
            g = _parse_commitment(s, period["current_fy"], segments, prev_of.get(s, ""))
            if g:
                guidance.append({**g, "quote": s, "speaker": sp})
                continue
            if PROMISE.search(s) and DATED.search(s) and CONCRETE.search(s) and not PAST.search(s) and not HEDGE_RX.search(s):
                fy, horizon = _period(s, period["current_fy"])
                commitments.append({"metric": "qualitative", "quote": s, "speaker": sp, "period_fy": fy,
                                    "horizon": horizon, "keys": _keys(s), "scope": "company"})
        future = bool(PROMISE.search(s)) or bool(re.search(r"\b(expected to|will be|by q[1-4]|going to)\b", s, re.I))
        done, late = bool(DONE.search(s)) and not future, bool(LATE.search(s))
        if done or late or (future and CONCRETE.search(s)):
            updates.append({"text": s, "done": done, "late": late, "future": not (done or late), "keys": _keys(s)})
    commitments.sort(key=lambda c: (-len(re.findall(r"\d", c["quote"])), len(c["quote"])))
    return {
        "version": EXTRACT_VERSION, "date": doc_date, "period": period, "management_speakers": mgmt[:8],
        "segments": sorted(segments)[:20],
        "stats": {"management_sentences": len(m_sents), "analyst_sentences": len(a_sents)},
        "tone": {"score": tone, "positive_terms": pos, "caution_terms": neg, "hedges": hedge},
        "themes": themes, "analyst_themes": a_themes,
        "highlights": _rank_sentences(highlights, 6), "concerns": _rank_sentences(concerns, 5),
        "guidance": guidance[:25], "commitments": commitments[:12], "updates": updates[:150],
        "outlook": outlook_mod.rank_outlook(outlook_items, 8),
        "forward_statements": _rank_sentences([s for s, _ in m_sents if FORWARD.search(s)], 14),
    }


def _rank_sentences(ss: list[str], k: int) -> list[str]:
    def score(s):
        return (min(3, len(re.findall(r"\d+(?:\.\d+)?\s*%|₹|crore|bn|billion", s, re.I))), -abs(len(s) - 180))
    seen, out = set(), []
    for s in sorted(ss, key=score, reverse=True):
        key = s[:60]
        if key not in seen:
            seen.add(key)
            out.append(s)
        if len(out) >= k:
            break
    return out


# ------------------------------------------------------------------------------ fetching + caching

def _cache_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:24]


def _cached(url: str) -> dict | None:
    doc = store["transcript_extracts"].find_one({"_id": _cache_id(url)})
    if doc and doc.get("version") == EXTRACT_VERSION:
        return doc
    return None


def _load(company_id: str, d: dict, fetch: bool) -> tuple[dict | None, str]:
    hit = _cached(d["url"])
    if hit:
        return hit, "cached"
    if not fetch:
        return None, "not fetched (ranking uses cached transcripts only)"
    from ..data_sources.fetcher import client
    from ..rag import ingest as rag_ingest

    if not client.allowed(d["url"]):
        return None, "skipped: robots.txt disallows"
    res = client.get(d["url"], timeout=40, retries=1)
    if not res.content.startswith(b"%PDF"):
        return None, "skipped: not a PDF"
    parsed = rag_ingest.parse(".pdf", res.content, max_pages=80)
    text = "\n".join(t for _, t in parsed["pages"])
    if len(text) < 2000:
        return None, "skipped: scanned PDF without text"
    ex = extract(text, d.get("date") or "")
    doc = {"_id": _cache_id(d["url"]), "url": d["url"], "company_id": company_id, "date": d.get("date"),
           "title": d.get("title"), "version": EXTRACT_VERSION, "created_at": now_iso(), "extract": ex}
    store["transcript_extracts"].update_one({"_id": doc["_id"]}, doc, upsert=True)
    return doc, "read"


# ------------------------------------------------------------------------------ actuals for verification

def _actuals(ds: dict) -> dict:
    A, Q = ds.get("annual") or {}, ds.get("quarterly") or {}
    fys = {}
    for i, lab in enumerate(ds.get("fy_labels") or []):
        m = re.search(r"(\d{4})", lab)
        if m:
            fys[int(m.group(1))] = i
    quarters = []
    for i, lab in enumerate(Q.get("labels") or []):
        fq = _quarter_label(lab)
        if fq:
            quarters.append((fq[0], fq[1], i))
    return {"A": A, "Q": Q, "fys": fys, "quarters": quarters}


def _ann(act, key, fy):
    i = act["fys"].get(fy)
    if i is None:
        return None
    seq = act["A"].get(key) or []
    return seq[i] if i < len(seq) and ok(seq[i]) else None


def _q_sum(act, key, fy, qs):
    seq = act["Q"].get(key) or []
    vals_ = [seq[i] for f, q, i in act["quarters"] if f == fy and q in qs and i < len(seq) and ok(seq[i])]
    return sum(vals_) if len(vals_) == len(qs) else None


def _measure(act: dict, metric: str, fy: int) -> tuple[float | None, str, bool]:
    """(actual value, what it is, complete?) for a fiscal year - full year if reported, else year-to-date."""
    if metric in ("revenue_growth", "pat_growth"):
        key = "sales" if metric == "revenue_growth" else "net_profit"
        cur, prev = _ann(act, key, fy), _ann(act, key, fy - 1)
        if ok(cur) and ok(prev) and prev > 0:
            return (cur / prev - 1) * 100, f"FY{str(fy)[2:]} reported {('revenue' if key == 'sales' else 'net profit')} growth", True
        done = sorted({q for f, q, _ in act["quarters"] if f == fy})
        if len(done) >= 2:
            a, b = _q_sum(act, key, fy, done), _q_sum(act, key, fy - 1, done)
            if ok(a) and ok(b) and b > 0:
                return (a / b - 1) * 100, f"FY{str(fy)[2:]} first {len(done)} quarters vs last year", False
        return None, "", False
    if metric == "ebitda_margin":
        s, e = _ann(act, "sales", fy), _ann(act, "ebitda", fy)
        if ok(s) and ok(e) and s > 0:
            return e / s * 100, f"FY{str(fy)[2:]} reported EBITDA margin", True
        done = sorted({q for f, q, _ in act["quarters"] if f == fy})
        if len(done) >= 2:
            s, e = _q_sum(act, "sales", fy, done), _q_sum(act, "ebitda", fy, done)
            if ok(s) and ok(e) and s > 0:
                return e / s * 100, f"FY{str(fy)[2:]} first {len(done)} quarters EBITDA margin", False
        return None, "", False
    if metric == "wc_days":
        v = _ann(act, "wc_days", fy)
        return (v, f"FY{str(fy)[2:]} working-capital days", True) if ok(v) else (None, "", False)
    if metric == "debt_free":
        b, eq = _ann(act, "borrowings", fy), _ann(act, "equity", fy)
        if ok(b) and ok(eq) and eq > 0:
            return b / eq, f"FY{str(fy)[2:]} debt/equity", True
        return None, "", False
    return None, "", False


def _judge_numeric(c: dict, actual: float, complete: bool) -> str:
    lo, hi, m = c["low"], c["high"], c["metric"]
    if m == "wc_days":
        good, close = actual <= (hi or lo) + 3, actual <= (hi or lo) + 10
    elif m == "debt_free":
        good, close = actual <= 0.05, actual <= 0.2
    elif m == "ebitda_margin":
        good, close = actual >= lo - 0.5, actual >= lo - 1.5
    else:
        good, close = actual >= lo - 0.5, actual >= lo * 0.75
    if complete:
        return "delivered" if good else "partly" if close else "missed"
    return "on_track" if good else "behind"


# ------------------------------------------------------------------------------ the analysis

SCORE = {"delivered": 1.0, "partly": 0.5, "missed": 0.0, "delayed": 0.25, "on_track": 0.75, "behind": 0.3}
WEIGHT = {"delivered": 1.0, "partly": 1.0, "missed": 1.0, "delayed": 1.0, "on_track": 0.5, "behind": 0.5}
LABEL = {"delivered": "Delivered", "partly": "Partly delivered", "missed": "Missed", "delayed": "Delayed",
         "on_track": "On track (year in progress)", "behind": "Behind (year in progress)", "pending": "Too early to judge",
         "no_follow_up": "Not mentioned again", "not_verifiable": "Segment-level - not checkable from company totals",
         "reiterated": "Reiterated"}


def analyse(ds: dict, *, fetch: bool = True, use_llm: bool = False, max_quarters: int | None = None, progress=None) -> dict:
    from ..config import settings

    p = progress or (lambda *_: None)
    k = max_quarters or settings.COMMENTARY_QUARTERS
    docs = [d for d in ds.get("documents", []) if d.get("doc_type") == "concall_transcript" and d.get("url")][:k]
    base = {"available": False, "quarters": [], "execution": None, "sources": [], "caveats": [], "version": EXTRACT_VERSION}
    if ds.get("country") != "IN":
        return {**base, "caveats": ["Earnings-call transcripts are read for Indian companies (via Screener / BSE) only."]}
    if not docs:
        return {**base, "caveats": ["No earnings-call transcripts are listed for this company on Screener."]}
    loaded, statuses = [], []
    for i, d in enumerate(docs):
        p(52 + int(6 * i / len(docs)), f"Reading earnings-call transcript {i + 1}/{len(docs)} ({d.get('date', '')})")
        try:
            doc, status = _load(ds["company_id"], d, fetch)
        except Exception as exc:  # noqa: BLE001 - one unreadable PDF must not fail the analysis
            doc, status = None, f"failed: {str(exc)[:120]}"
        statuses.append({"date": d.get("date"), "url": d["url"], "status": status})
        if doc:
            loaded.append(doc)
    if not loaded:
        return {**base, "sources": statuses, "caveats": ["Transcripts could not be read: " + "; ".join(
            f"{s['date']}: {s['status']}" for s in statuses[:3])]}
    # newest first in Screener; analyse oldest -> newest
    loaded.sort(key=lambda x: (x["extract"]["period"].get("fy") or 0, x["extract"]["period"].get("q") or 0))
    quarters = [_quarter_view(x) for x in loaded]
    _theme_shifts(quarters)
    act = _actuals(ds)
    execution = _execution(loaded, act)
    try:
        tracker = outlook_mod.track(loaded, act)
    except Exception as exc:  # noqa: BLE001 - the tracker is additive
        tracker = {"available": False, "statements": [], "columns": [], "reason": str(exc)[:200]}
    latest = loaded[-1]
    out = {
        "available": True, "quarters": quarters, "latest": quarters[-1], "execution": execution,
        "tone_trend": _tone_trend(quarters), "sources": statuses, "outlook": tracker, "version": EXTRACT_VERSION,
        "caveats": ["Statements are extracted automatically from transcripts; read the quote before relying on it.",
                    "Guidance is checked only where the company-wide figure can be measured from reported results; "
                    "segment targets are listed but not scored."],
    }
    if use_llm:
        p(59, "Summarising the latest earnings call")
        out["latest_summary"] = _llm_summary(latest)
        if execution and execution.get("checks"):
            _llm_judge(execution, loaded)
    if execution:
        _score(execution)
    out["summary"] = _summary_line(out)
    return out


def _quarter_view(doc: dict) -> dict:
    ex = doc["extract"]
    top = sorted(ex["themes"].items(), key=lambda kv: -kv[1])
    a_top = sorted(ex["analyst_themes"].items(), key=lambda kv: -kv[1])
    return {"date": doc.get("date"), "label": ex["period"]["label"], "url": doc["url"], "tone": ex["tone"],
            "themes": [{"theme": t, "mentions": n} for t, n in top if n > 0][:6],
            "analyst_focus": [t for t, n in a_top if n > 0][:4],
            "highlights": ex["highlights"], "concerns": ex["concerns"],
            "guidance": [{"metric": g["metric"], "low": g["low"], "high": g["high"], "unit": g["unit"], "scope": g["scope"],
                          "period": f"FY{str(g['period_fy'])[2:]}" if g.get("period_fy") else None, "horizon": g["horizon"],
                          "quote": g["quote"]} for g in ex["guidance"]][:8],
            "commitments": [c["quote"] for c in ex["commitments"]][:5],
            "management_speakers": ex["management_speakers"], "_themes": ex["themes"]}


def _theme_shifts(quarters: list[dict]) -> None:
    for prev, cur in zip(quarters, quarters[1:]):
        new, faded = [], []
        tot_p = sum(prev["_themes"].values()) or 1
        tot_c = sum(cur["_themes"].values()) or 1
        for t in THEMES:
            a, b = prev["_themes"].get(t, 0) / tot_p, cur["_themes"].get(t, 0) / tot_c
            if b - a >= 0.04 and cur["_themes"].get(t, 0) >= 4:
                new.append(t)
            elif a - b >= 0.04 and prev["_themes"].get(t, 0) >= 4:
                faded.append(t)
        cur["more_talk_about"], cur["less_talk_about"] = new[:3], faded[:3]
    for q in quarters:
        q.pop("_themes", None)


def _tone_trend(quarters: list[dict]) -> dict:
    series = [q["tone"]["score"] for q in quarters]
    s = slope([x for x in series if ok(x)]) if len([x for x in series if ok(x)]) >= 3 else None
    direction = None if s is None else "improving" if s > 4 else "deteriorating" if s < -4 else "steady"
    return {"series": [{"label": q["label"], "score": q["tone"]["score"]} for q in quarters], "direction": direction,
            "slope_per_quarter": round(s, 1) if ok(s) else None}


def _execution(loaded: list[dict], act: dict) -> dict:
    """Old guidance vs what happened; dated commitments vs what management said later."""
    latest_fy = max(act["fys"]) if act["fys"] else None
    checks, revisions = [], []
    # ---- numeric guidance: one check per (metric, target year), first statement wins; track later revisions
    groups: dict[tuple, list] = {}
    for doc in loaded:
        ex = doc["extract"]
        for g in ex["guidance"]:
            key = (g["metric"], g["scope"], g.get("period_fy") if g["horizon"] != "long_term" else "LT")
            groups.setdefault(key, []).append((ex["period"]["label"], doc.get("date"), g))
    for (metric, scope, fy), items in groups.items():
        said_label, said_date, g = items[0]
        check = {"type": "guidance", "metric": metric, "scope": scope, "said_in": said_label, "said_on": said_date,
                 "quote": g["quote"], "speaker": g.get("speaker"), "low": g["low"], "high": g["high"], "unit": g["unit"],
                 "target": f"FY{str(fy)[2:]}" if isinstance(fy, int) else ("long term" if fy == "LT" else None),
                 "times_repeated": len(items)}
        lows = [it[2]["low"] for it in items if ok(it[2]["low"])]
        # a revision only makes sense for the same company-wide target year (long-term ranges get restated loosely)
        if metric != "debt_free" and scope == "company" and isinstance(fy, int) and len(lows) >= 2 and lows[-1] != lows[0]:
            direction = "raised" if (lows[-1] > lows[0]) ^ (metric == "wc_days") else "cut"
            check["revision"] = {"direction": direction, "from": [items[0][2]["low"], items[0][2]["high"]],
                                 "to": [items[-1][2]["low"], items[-1][2]["high"]], "in": items[-1][0]}
            revisions.append({"metric": metric, "scope": scope, **check["revision"]})
        cur_margin = _measure(act, "ebitda_margin", latest_fy)[0] if latest_fy else None
        if scope == "company" and metric == "ebitda_margin" and ok(cur_margin) and ok(g["low"]) and \
                abs((g["low"] + (g["high"] or g["low"])) / 2 - cur_margin) > 4:
            # a 'company' margin target far from the company's actual margin is almost always a segment target
            check["scope"] = scope = "segment"
            check["note"] = f"probably a segment target - the company-wide EBITDA margin is {cur_margin:.1f}%"
        if scope != "company":
            check["outcome"] = "not_verifiable"
        elif not isinstance(fy, int):
            check["outcome"] = "pending"
            if latest_fy:
                v, what, _ = _measure(act, metric, latest_fy)
                if ok(v):
                    check["actual"], check["checked_against"] = round(v, 2 if metric == "debt_free" else 1), what + " (latest)"
        else:
            v, what, complete = _measure(act, metric, fy)
            if not ok(v):
                check["outcome"] = "pending"
            else:
                check["actual"] = round(v, 2 if metric == "debt_free" else 1)
                check["checked_against"] = what
                check["outcome"] = _judge_numeric(check, v, complete)
        checks.append(check)
    # ---- dated qualitative commitments: look for updates in later calls
    for i, doc in enumerate(loaded[:-1]):
        later = loaded[i + 1:]
        ex = doc["extract"]
        for c in ex["commitments"][:6]:
            check = {"type": "commitment", "metric": "qualitative", "scope": "company", "said_in": ex["period"]["label"],
                     "said_on": doc.get("date"), "quote": c["quote"], "speaker": c.get("speaker"),
                     "target": f"FY{str(c['period_fy'])[2:]}" if c.get("period_fy") else None}
            keys = set(c.get("keys") or [])
            # only a dated promise ('by Q4', 'this fiscal', 'FY26') can be late; open-ended plans stay pending
            deadline_passed = bool(c.get("period_fy") and latest_fy and c["period_fy"] <= latest_fy
                                   and c.get("horizon") != "unspecified")
            # best evidence: an outcome statement (done / late) beats a restated promise; later calls beat earlier
            best, best_rank = None, (0, 0, 0)
            for j, ld in enumerate(later):
                for u in ld["extract"]["updates"]:
                    n = len(keys & set(u["keys"]))
                    if n < 2:
                        continue
                    rank = (0 if u.get("future") else 1, n, j)
                    if rank > best_rank:
                        best, best_rank = (u, ld["extract"]["period"]["label"]), rank
            if best:
                u, lab = best
                check["update"] = {"in": lab, "text": u["text"]}
                if u.get("future"):
                    # still being promised in a later call: late if the original deadline has passed, else pending
                    check["outcome"] = "delayed" if deadline_passed else "pending"
                    check["note"] = "restated as a future plan in a later call"
                else:
                    check["outcome"] = "partly" if u["done"] and u["late"] else "delivered" if u["done"] else "delayed"
            else:
                check["outcome"] = "no_follow_up" if deadline_passed else "pending"
            check["candidates"] = _candidates(c, later)
            checks.append(check)
    _dedupe(checks)
    return {"checks": checks, "revisions": revisions}


def _candidates(c: dict, later: list[dict]) -> list[dict]:
    """Later management sentences that share words with a commitment (for the LLM judge)."""
    keys = set(c.get("keys") or [])
    scored = []
    for ld in later:
        ex = ld["extract"]
        pool = ex["updates"] + [{"text": s, "keys": _keys(s)} for s in ex["forward_statements"] + ex["highlights"]]
        for u in pool:
            n = len(keys & set(u["keys"]))
            if n >= 1:
                scored.append((n, ex["period"]["label"], u["text"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"in": lab, "text": t} for _, lab, t in scored[:5]]


def _dedupe(checks: list[dict]) -> None:
    seen = set()
    for c in list(checks):
        key = re.sub(r"\W+", " ", c["quote"].lower())[:80]
        if key in seen:
            checks.remove(c)
        seen.add(key)


def _score(execution: dict) -> None:
    # numeric guidance checked against reported results counts fully; auto-matched commitments count half
    pts = [(SCORE[c["outcome"]], WEIGHT[c["outcome"]] * (1.0 if c["type"] == "guidance" or c.get("judged_by") else 0.5))
           for c in execution["checks"] if c.get("outcome") in SCORE]
    cuts = sum(1 for r in execution["revisions"] if r["direction"] == "cut")
    raised = sum(1 for r in execution["revisions"] if r["direction"] == "raised")
    pts += [(0.2, 0.75)] * cuts + [(0.9, 0.5)] * raised
    counts: dict[str, int] = {}
    for c in execution["checks"]:
        counts[c.get("outcome", "pending")] = counts.get(c.get("outcome", "pending"), 0) + 1
    execution["counts"] = counts
    execution["labels"] = LABEL
    w = sum(x[1] for x in pts)
    if w < 1:
        execution["score"], execution["rating"] = None, "not enough checkable statements"
        return
    prior, k = 0.6, 1.5  # shrink toward 'average' when only a few statements could be checked
    sc = 100 * (sum(s * wt for s, wt in pts) + prior * k) / (w + k)
    execution["score"] = round(sc, 1)
    execution["checkable"] = round(w, 1)
    execution["rating"] = "reliable" if sc >= 70 else "mostly delivers" if sc >= 55 else "mixed" if sc >= 40 else "often misses"


def _summary_line(out: dict) -> str:
    q = out["latest"]
    parts = [f"Latest call ({q['label']}): management tone {_tone_word(q['tone']['score'])}"]
    tt = out["tone_trend"].get("direction")
    if tt:
        parts[-1] += f", {tt} over {len(out['quarters'])} quarters"
    ex = out.get("execution") or {}
    if ex.get("score") is not None:
        c = ex["counts"]
        parts.append(f"execution record {ex['rating']} ({ex['score']:.0f}/100): {c.get('delivered', 0)} delivered, "
                     f"{c.get('partly', 0)} partly, {c.get('missed', 0) + c.get('delayed', 0)} missed/delayed, "
                     f"{c.get('on_track', 0)} on track, {c.get('pending', 0)} too early")
    ol = out.get("outlook") or {}
    if ol.get("score") is not None:
        n = ol["counts"]
        parts.append(f"outlook vs later quarterly results {ol['rating']} ({ol['score']:.0f}/100): "
                     f"{n.get('borne_out', 0) + n.get('beat', 0)} borne out, {n.get('mixed', 0)} mixed, "
                     f"{n.get('not_borne_out', 0)} not borne out")
    return "; ".join(parts) + "."


def _tone_word(s) -> str:
    if not ok(s):
        return "unclear"
    return "very positive" if s >= 60 else "positive" if s >= 25 else "balanced" if s >= -10 else "cautious"


# ------------------------------------------------------------------------------ optional LLM layer (cached)

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "positives": {"type": "array", "items": {"type": "string"}},
        "concerns": {"type": "array", "items": {"type": "string"}},
        "guidance": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "positives", "concerns", "guidance"],
}
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"verdicts": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "integer"},
        "verdict": {"type": "string", "enum": ["delivered", "partly", "delayed", "missed", "no_update"]},
        "reason": {"type": "string"}}, "required": ["id", "verdict", "reason"]}}},
    "required": ["verdicts"],
}


def _llm_summary(doc: dict) -> dict | None:
    if doc.get("llm_summary"):
        return doc["llm_summary"]
    from ..agents import llm

    if not llm.available():
        return None
    ex = doc["extract"]
    body = "\n".join(["OPENING REMARKS / RESULTS:", *ex["highlights"], "", "FORWARD-LOOKING STATEMENTS:",
                      *ex["forward_statements"], "", "CHALLENGES MENTIONED:", *ex["concerns"]])[:7000]
    res = llm.structured(
        "You summarise an Indian listed company's earnings call for an investor, using only the quoted sentences. "
        "Plain English, no jargon, no LaTeX, no investment advice. summary: 3-4 sentences on what management said "
        "about the quarter and the outlook. positives/concerns: up to 4 short bullets each. guidance: up to 4 bullets "
        "with any targets management gave, keeping their exact numbers.",
        f"Call: {ex['period']['label']} ({doc.get('date')})\n\n<transcript_extract>\n{body}\n</transcript_extract>",
        SUMMARY_SCHEMA)
    if res:
        res["model"] = llm.model_name()
        store["transcript_extracts"].update_one({"_id": doc["_id"]}, {"llm_summary": res})
        doc["llm_summary"] = res
    return res


def _llm_judge(execution: dict, loaded: list[dict]) -> None:
    """Ask the LLM whether each qualitative commitment was met, given later management statements."""
    from ..agents import llm

    items = [c for c in execution["checks"] if c["type"] == "commitment" and c.get("candidates")][:10]
    if not items or not llm.available():
        return
    key = hashlib.sha1("|".join(c["quote"][:80] for c in items).encode()).hexdigest()[:16]
    holder = loaded[-1]
    cached = (holder.get("llm_judge") or {}).get(key)
    if not cached:
        lines = []
        for i, c in enumerate(items):
            lines.append(f"[{i}] Said in {c['said_in']}: \"{c['quote']}\"")
            lines += [f"    later ({u['in']}): \"{u['text']}\"" for u in c["candidates"]]
        res = llm.structured(
            "You check whether company management did what it said on earlier earnings calls. For each numbered "
            "commitment, read only the later statements listed under it. verdict: delivered (later statements say it "
            "happened), partly, delayed (later statements mention delay/deferral), missed (clearly not achieved), or "
            "no_update (later statements do not address it - silence is NOT a miss). If a later statement repeats the plan with a "
            "later date, that is delayed. reason: one short sentence citing the later statement.",
            "\n".join(lines)[:7500], JUDGE_SCHEMA)
        if not res:
            return
        cached = res["verdicts"]
        store["transcript_extracts"].update_one({"_id": holder["_id"]}, {"llm_judge": {**(holder.get("llm_judge") or {}), key: cached}})
    for v in cached:
        if 0 <= v.get("id", -1) < len(items):
            c = items[v["id"]]
            verdict = v["verdict"]
            if verdict == "missed" and re.search(r"\b(do(?:es)? not (?:confirm|mention|address)|no (?:mention|update)|not mentioned)\b",
                                                 v.get("reason") or "", re.I):
                verdict = "no_update"  # silence is not evidence of a miss
            if verdict == "no_update":
                if c["outcome"] in ("delivered", "partly", "delayed"):
                    continue  # keep the rule-based finding when it found a matching update
                verdict = c["outcome"]
            c["outcome"] = verdict
            c["judged_by"] = "AI reading of later calls"
            c["reason"] = v.get("reason")


def for_ranking(ds: dict, fetch: bool) -> dict | None:
    """Compact execution record used in the ranking (rule-based only, so every company is judged the same way)."""
    try:
        res = analyse(ds, fetch=fetch, use_llm=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("commentary for ranking failed: %s", exc)
        return None
    return res if res.get("available") else None

"""News against the share price, bulk/block deals, insider trades and delivery volumes for one stock."""
from __future__ import annotations

import re
from bisect import bisect_left
from statistics import mean, pstdev

from ..sentiment.analyzer import classify_event

# filings every company makes as routine; they rarely move a price
ROUTINE = re.compile(r"trading window|newspaper|analyst|investors? ?meet|investor\(s\)|con\.? ?call|loss of share|esop|esos|registrar|address|"
                     r"corrigendum|certificate|shareholders? ?meeting|\bagm\b|annual general meeting|postal ballot|duplicate|recording|"
                     r"transcript|^notice|monitoring agency|options to purchase|secretarial|sustainability report|iepf|record date", re.I)
# "10 stocks to buy" lists name a company without saying anything new about it
LISTICLE = re.compile(r"\b(?:\d+|ten|five|top|these) (?:[\w-]+ ){0,3}(?:stocks|shares|picks|laggards|gainers|losers)\b|stocks to (?:buy|watch|bet)|"
                      r"stock picks|stocks? in (?:news|focus)|stock market (?:highlights|live)|fresh .?buy.? calls", re.I)
VAGUE = re.compile(r"^(general )?updates?$|^announcement$|^press release$|^outcome of board meeting$|^disclosure of material issue$", re.I)
LABELS = {"results": "Results", "order_win": "Order win", "capacity_capex": "Capacity", "corporate_action": "Corporate action",
          "fundraise": "Fund raising", "m_and_a": "Deal or stake", "management_change": "Management change",
          "regulatory_legal": "Regulatory or legal", "rating": "Rating", "governance": "Governance"}


# ------------------------------------------------------------------ news and price moves

def moves(days: list[dict], index: dict[str, float]) -> list[dict]:
    """Each day's return, and the part the market does not explain (return minus the Nifty 500 return)."""
    out = []
    for r in days:
        if r.get("prev_close"):
            ret = r["close"] / r["prev_close"] - 1
            out.append({**r, "ret": ret, "excess": ret - index.get(r["date"], 0.0)})
    return out


def trading_day(dates: list[str], day: str, time: str | None) -> str | None:
    """The first session that could react: filings after the 15:30 close, and anything on a holiday, count for the next one."""
    i = bisect_left(dates, day)
    if i < len(dates) and dates[i] == day and time and time >= "15:30":
        i += 1
    return dates[i] if i < len(dates) else None


def _kind(text: str) -> str:
    if re.search(r"insolvency|\bnclt\b|\bnclat\b|tribunal|high court|supreme court", text, re.I):
        return "regulatory_legal"          # "order passed by NCLAT" is not an order win
    if re.search(r"regulations? (?:30 (?:and|&) )?33\b", text, re.I):
        return "results"                   # Regulation 33 is the quarterly-results filing
    text = re.sub(r"\bsebi\b \(?listing|securities and exchange board of india \(?listing", " ", text, flags=re.I)   # legal boilerplate
    kind = classify_event(text)
    if kind == "order_win" and not re.search(r"\b(?:bags?|secures?|wins?|won|awarded|receiv\w+|letter of (?:award|intent)|loa)\b|orders? (?:worth|from|for|book)", text, re.I):
        return "other"                     # "futures contract approved" is not an order win
    return kind


def _routine(title: str, text: str, kind: str, filing: bool) -> bool:
    if not filing:
        return bool(LISTICLE.search(title))
    return bool(ROUTINE.search(title) or kind == "investor_meet"
                or VAGUE.search(title) and re.search(r"investor|stock options|\besop|\besos|newspaper|meetings? with|registrar|share transfer agent|\besg\b|environmental, social", text, re.I))


def news_impact(items: list[dict], mv: list[dict], limit: int = 30) -> dict:
    by = {m["date"]: m for m in mv}
    dates = [m["date"] for m in mv]
    sd = pstdev([m["excess"] for m in mv]) if len(mv) >= 20 else None
    line = max(2 * sd, 0.02) if sd else None
    rows, seen = [], set()
    for i in items:
        blob = f"{i.get('title') or ''} {i.get('summary') or ''}".strip()
        key = re.sub(r"\W+", "", blob.lower())[:90]
        if not blob or key in seen:
            continue
        seen.add(key)
        kind = _kind(blob)
        session = trading_day(dates, i["date"], i.get("time")) if i.get("date") else None
        m = by.get(session)
        rows.append({"date": i.get("date"), "time": i.get("time"), "title": i.get("title"), "summary": i.get("summary"), "url": i.get("url"),
                     "vague": bool(VAGUE.search(i.get("title") or "")), "source": i.get("source"), "kind": LABELS.get(kind, "Other"), "session": session,
                     "routine": _routine(i.get("title") or "", blob, kind, i.get("kind") == "announcement"),
                     "ret": round(m["ret"], 4) if m else None, "excess": round(m["excess"], 4) if m else None,
                     "sharp": bool(m and line and abs(m["excess"]) >= line)})
    rows.sort(key=lambda r: (r["date"] or "", r["time"] or ""), reverse=True)
    sharp = []
    for m in mv:
        if line and abs(m["excess"]) >= line:
            near = sorted((r for r in rows if r["session"] == m["date"]), key=lambda r: r["routine"])
            sharp.append({"date": m["date"], "ret": round(m["ret"], 4), "excess": round(m["excess"], 4), "deliv_pct": m.get("deliv_pct"),
                          "items": [{k: r[k] for k in ("title", "summary", "vague", "url", "source", "kind", "routine")} for r in near[:3]]})
    sharp.sort(key=lambda s: s["date"], reverse=True)
    material = [r for r in rows if not r["routine"]]
    return {"items": material[:limit], "routine_hidden": len(rows) - len(material), "sharp_days": sharp[:12],
            "threshold": round(line, 4) if line else None, "typical_move": round(sd, 4) if sd else None}


# ------------------------------------------------------------------ bulk and block deals

def _family(client: str) -> str:
    """First telling word of a client name: 'SCHRODER PACIFIC FUND' and 'SCHRODER EMEG MKTS' are one family."""
    words = [w for w in re.findall(r"[A-Z0-9]+", client.upper()) if w not in ("THE", "M", "S", "MS", "MR", "MRS")]
    return words[0] if words else ""


def _mark_transfers(rows: list[dict]) -> None:
    """Same day, same quantity, opposite sides, same family of funds: shares moved between related accounts."""
    for b in rows:
        if b["side"] != "BUY" or b["transfer"]:
            continue
        for s in rows:
            if (s["side"] == "SELL" and not s["transfer"] and s["date"] == b["date"] and abs(s["qty"] - b["qty"]) <= 0.01 * b["qty"]
                    and len(_family(b["client"])) >= 3 and _family(b["client"]) == _family(s["client"])):
                b["transfer"] = s["transfer"] = True
                break


def deal_view(deals: list[dict]) -> dict:
    """One row per client per day. Same-day round trips and transfers between related funds are listed but not added up."""
    groups: dict[tuple, dict] = {}
    for d in deals:
        g = groups.setdefault((d["date"], d["client"].upper()), {"date": d["date"], "client": d["client"], "types": set(),
                                                                  "BUY": 0.0, "SELL": 0.0, "BUY_cr": 0.0, "SELL_cr": 0.0})
        g[d["side"]] += d["qty"]
        g[d["side"] + "_cr"] += d["value_cr"]
        g["types"].add(d["type"])
    rows, net = [], {}
    for g in groups.values():
        gross, qty, val = g["BUY"] + g["SELL"], g["BUY"] - g["SELL"], g["BUY_cr"] - g["SELL_cr"]
        same_day = bool(g["BUY"] and g["SELL"]) and abs(qty) <= 0.1 * gross
        rows.append({"date": g["date"], "client": g["client"], "type": " + ".join(sorted(g["types"])), "same_day": same_day, "transfer": False,
                     "side": "BOTH" if same_day else "BUY" if qty > 0 else "SELL", "qty": gross / 2 if same_day else abs(qty),
                     "price": round((g["BUY_cr"] + g["SELL_cr"]) * 1e7 / gross, 2),
                     "value_cr": round((g["BUY_cr"] + g["SELL_cr"]) / 2 if same_day else abs(val), 2)})
    _mark_transfers(rows)
    real = [r for r in rows if not r["same_day"] and not r["transfer"]]
    for r in real:
        n = net.setdefault(r["client"].upper(), {"client": r["client"], "value_cr": 0.0})
        n["value_cr"] = round(n["value_cr"] + (r["value_cr"] if r["side"] == "BUY" else -r["value_cr"]), 2)
    rows.sort(key=lambda r: (r["date"], r["value_cr"]), reverse=True)
    ranked = sorted(net.values(), key=lambda n: -n["value_cr"])
    bought = sum(r["value_cr"] for r in real if r["side"] == "BUY")
    sold = sum(r["value_cr"] for r in real if r["side"] == "SELL")
    if not rows:
        text = "No bulk or block deals were reported on NSE in the last 12 months."
    elif not real:
        text = "Every bulk or block entry in the last 12 months was either bought and sold on the same day or moved between related funds, so none shows lasting buying or selling."
    else:
        text = f"In 12 months, named clients bought ₹{bought:,.0f} crore and sold ₹{sold:,.0f} crore through bulk and block deals."
        if len(rows) > len(real):
            text += " Same-day round trips and transfers between related funds are left out of these totals."
    return {"rows": rows[:40], "total": len(rows), "buyers": [n for n in ranked if n["value_cr"] > 0][:5],
            "sellers": [n for n in reversed(ranked) if n["value_cr"] < 0][:5], "bought_cr": round(bought, 1), "sold_cr": round(sold, 1),
            "summary": text}


# ------------------------------------------------------------------ insiders

def _is_market(t: dict) -> bool:
    mode = (t.get("mode") or "").lower()
    return ((t.get("type") or "").lower() in ("buy", "sell") and bool(re.search(r"market|block deal|bulk deal", mode))
            and not re.search(r"off[ -]market", mode) and not re.search(r"derivative|option|future|warrant", (t.get("instrument") or "").lower()))


def insider_view(trades: list[dict], since_90: str) -> dict:
    """Only open-market trades are added up. Gifts, stock options, pledges and family transfers are listed but not counted."""
    trades = [{**t, "market": _is_market(t), "value_cr": round((t.get("value") or 0) / 1e7, 2),
               "promoter": "promoter" in (t.get("category") or "").lower()} for t in trades]

    def net(rows):
        total = lambda side: round(sum(t["value_cr"] for t in rows if t["type"].lower() == side), 2)  # noqa: E731
        return {"buy_cr": total("buy"), "sell_cr": total("sell")}

    mk = [t for t in trades if t["market"]]
    year, recent = net(mk), net([t for t in mk if (t.get("to") or t["filed"]) >= since_90])
    promoter = net([t for t in mk if t["promoter"]])
    cr = lambda v: f"₹{v:,.1f} crore"  # noqa: E731
    if not trades:
        text = "No insider trades were disclosed on NSE in the last 12 months."
    elif not mk:
        text = "Insiders disclosed changes in the last 12 months, but none were open-market trades. They were gifts, stock options, pledges or transfers."
    else:
        text = f"In 12 months, insiders bought {cr(year['buy_cr'])} and sold {cr(year['sell_cr'])} in the open market."
        if promoter["buy_cr"] or promoter["sell_cr"]:
            text += f" Promoters bought {cr(promoter['buy_cr'])} and sold {cr(promoter['sell_cr'])} of that."
        text += (f" In the last 90 days, insiders bought {cr(recent['buy_cr'])} and sold {cr(recent['sell_cr'])}."
                 if recent["buy_cr"] or recent["sell_cr"] else " There were no open-market trades in the last 90 days.")
    return {"rows": trades[:40], "total": len(trades), "year": year, "last_90": recent, "promoter": promoter, "summary": text}


# ------------------------------------------------------------------ delivery

def delivery_view(days: list[dict]) -> dict:
    d = [r for r in days if r.get("deliv_qty") and r.get("volume") and r.get("deliv_pct") is not None]
    if len(d) < 40:
        return {"available": False, "summary": "NSE does not have enough delivery data for this stock yet."}
    def typical(rows, key):
        """Average without the top and bottom tenth: one index-change or block-deal day can be ten times normal."""
        vals = sorted(r[key] for r in rows)
        cut = len(vals) // 10
        return mean(vals[cut:len(vals) - cut])

    last20, before = d[-20:], d[:-20]
    usual = typical(before, "deliv_qty")
    vs = typical(last20, "deliv_qty") / usual - 1
    change = last20[-1]["close"] / d[-21]["close"] - 1
    up = sum(r["deliv_qty"] for r in last20 if r["prev_close"] and r["close"] > r["prev_close"])
    down = sum(r["deliv_qty"] for r in last20 if r["prev_close"] and r["close"] < r["prev_close"])
    tilt = up / max(1, up + down)
    # a signal needs more delivered shares than usual AND most of them on rising (or falling) days
    if vs >= 0.15 and change > 0.02 and tilt >= 0.55:
        signal, word = "Accumulation", "More shares than usual are being taken home while the price rises, which often points to steady buying."
    elif vs >= 0.15 and change < -0.02 and tilt <= 0.45:
        signal, word = "Distribution", "More shares than usual are being delivered while the price falls, which often points to steady selling."
    elif vs <= -0.15 and change > 0.05:
        signal, word = "Weak rally", "The price has risen on fewer delivered shares than usual, so short-term traders may be driving it."
    else:
        signal, word = "No clear signal", "Delivery volumes show no clear buying or selling pattern."
    spikes = [{"date": r["date"], "deliv_qty": r["deliv_qty"], "deliv_pct": r["deliv_pct"], "times": round(r["deliv_qty"] / usual, 1),
               "ret": round(r["close"] / r["prev_close"] - 1, 4) if r["prev_close"] else None} for r in d[-65:] if r["deliv_qty"] >= 2 * usual]
    pct20, pct_before = typical(last20, "deliv_pct"), typical(before, "deliv_pct")
    return {"available": True, "signal": signal, "latest": {k: d[-1][k] for k in ("date", "deliv_pct", "deliv_qty", "volume", "close")},
            "pct_20d": round(pct20, 1), "pct_before": round(pct_before, 1), "qty_vs_before": round(vs, 3), "price_change_20d": round(change, 4),
            "spikes": sorted(spikes, key=lambda s: s["date"], reverse=True)[:8], "days_compared": len(before),
            "series": [{k: r[k] for k in ("date", "deliv_qty", "deliv_pct", "close")} for r in d[-65:]],
            "summary": f"{word} On a typical day in the last 20 sessions, {pct20:.0f}% of traded shares were delivered, against {pct_before:.0f}% in the {len(before)} sessions before. "
                       f"The number of delivered shares was {abs(vs) * 100:.0f}% {'higher' if vs >= 0 else 'lower'}, and the price {'rose' if change >= 0 else 'fell'} {abs(change) * 100:.1f}%."}

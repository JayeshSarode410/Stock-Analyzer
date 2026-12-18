"""Peer comparison: the company against listed companies in the same industry (Screener's public industry pages)."""
from __future__ import annotations

import re
from statistics import median

from bs4 import BeautifulSoup

from ..data_sources.fetcher import client

BASE = "https://www.screener.in"
MAX_PEERS = 8
MIN_INDUSTRY = 4      # fewer listed companies than this: widen to the broad industry

# key, label, unit, higher is better (None = neither)
METRICS = [
    ("market_cap", "Market cap", "cr", None), ("pe", "P/E", "x", False), ("roce", "ROCE", "%", True),
    ("sales_q", "Quarterly sales", "cr", None), ("sales_growth", "Sales growth (quarter, YoY)", "%", True),
    ("profit_q", "Quarterly profit", "cr", None), ("profit_growth", "Profit growth (quarter, YoY)", "%", True),
    ("margin", "Net margin (quarter)", "%", True), ("div_yield", "Dividend yield", "%", None),
]
_COLS = {"cmp": r"\bCMP\b", "pe": r"^P/E$", "market_cap": r"Mar Cap", "div_yield": r"Div Yld", "profit_q": r"NP Qtr",
         "profit_growth": r"Qtr Profit Var", "sales_q": r"Sales Qtr", "sales_growth": r"Qtr Sales Var", "roce": r"^ROCE"}


def _num(t: str):
    t = re.sub(r"[,%\s]", "", t or "")
    try:
        return float(t)
    except ValueError:
        return None


def parse_industry(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    rows, cols = [], {}
    for tr in soup.select("table tr"):
        cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        a = tr.select_one('a[href^="/company/"]')
        if not a:
            if tr.find("th") and not cols:
                cols = {k: i for k, rx in _COLS.items() for i, c in enumerate(cells) if re.search(rx, c)}
            continue
        slug = a["href"].split("/")[2]
        row = {"symbol": slug, "name": re.sub(r"\s+", " ", a.get_text(" ", strip=True)), "url": BASE + a["href"],
               **{k: (_num(cells[i]) if i < len(cells) else None) for k, i in cols.items()}}
        if row.get("profit_q") is not None and row.get("sales_q"):
            row["margin"] = round(row["profit_q"] / row["sales_q"] * 100, 1)
        if row["symbol"] not in {r["symbol"] for r in rows}:
            rows.append(row)
    return {"industry": re.sub(r"\s+Companies$", "", h1.get_text(" ", strip=True)) if h1 else "", "rows": rows}


def choose(rows: list[dict], symbol: str, k: int = MAX_PEERS) -> tuple[dict | None, list[dict]]:
    """The company's own row and the k peers closest to it in size (on a ratio scale), largest first."""
    me = next((r for r in rows if r["symbol"].upper() == symbol.upper()), None)
    others = [r for r in rows if r is not me and r.get("market_cap")]
    if me and me.get("market_cap"):
        others.sort(key=lambda r: max(r["market_cap"], me["market_cap"]) / max(1e-9, min(r["market_cap"], me["market_cap"])))
    return me, sorted(others[:k], key=lambda r: -r["market_cap"])


LENDERS = re.compile(r"bank|finance|financial|nbfc|insurance|lending", re.I)


def compare(me: dict, peers: list[dict], industry: str = "") -> list[dict]:
    out = []
    for key, label, unit, better in METRICS:
        if key == "roce" and LENDERS.search(industry):    # borrowing is a lender's raw material, so ROCE says little
            continue
        vals = [p[key] for p in peers if p.get(key) is not None and not (key == "pe" and p[key] <= 0)]
        mine = me.get(key)
        if key == "pe" and mine is not None and mine <= 0:
            mine = None
        if not vals:
            continue
        row = {"key": key, "label": label, "unit": unit, "company": mine, "median": round(median(vals), 2), "n": len(vals) + (mine is not None)}
        if mine is not None:
            row["rank"] = 1 + sum(v > mine for v in vals)         # 1 = highest value in the group
            if better is not None:
                row["verdict"] = "in line" if abs(mine - row["median"]) <= abs(row["median"]) * 0.05 else \
                    "better" if (mine > row["median"]) == better else "worse"
                if key == "pe":
                    row["verdict"] = {"better": "cheaper", "worse": "dearer"}.get(row["verdict"], row["verdict"])
        out.append(row)
    return out


def summarise(name: str, cmp: list[dict]) -> str:
    c = {r["key"]: r for r in cmp if r.get("company") is not None}
    bits = []
    if "pe" in c and c["pe"]["median"]:
        g = c["pe"]["company"] / c["pe"]["median"] - 1
        bits.append(f"{name} trades at {c['pe']['company']:.1f} times earnings against a peer median of {c['pe']['median']:.1f}"
                    + (f", {abs(g) * 100:.0f}% {'dearer' if g > 0 else 'cheaper'}." if abs(g) > 0.05 else ", about the same."))
    strong = [c[k]["label"].replace(" (quarter, YoY)", "").replace(" (quarter)", "") for k in ("roce", "sales_growth", "profit_growth", "margin")
              if k in c and c[k].get("verdict") == "better"]
    weak = [c[k]["label"].replace(" (quarter, YoY)", "").replace(" (quarter)", "") for k in ("roce", "sales_growth", "profit_growth", "margin")
            if k in c and c[k].get("verdict") == "worse"]
    low = lambda xs: " and ".join(filter(None, [", ".join(xs[:-1]), xs[-1]])) if xs else ""  # noqa: E731
    fix = lambda s: s if s.startswith("ROCE") else s[0].lower() + s[1:]                       # noqa: E731
    if strong:
        bits.append(f"It beats the peer median on {low([fix(s) for s in strong])}.")
    if weak:
        bits.append(f"It is below the peer median on {low([fix(s) for s in weak])}.")
    if "pe" in c:
        v = c["pe"].get("verdict")
        if v == "dearer" and len(weak) > len(strong):
            bits.append("The higher multiple is not backed by better recent numbers.")
        elif v == "dearer" and strong and not weak:
            bits.append("The better recent numbers go some way to explaining the higher multiple.")
        elif v == "cheaper" and strong and not weak:
            bits.append("It is cheaper despite better recent numbers, so check what the market is worried about.")
    return " ".join(bits)


def build(symbol: str, name: str) -> dict:
    page = client.get(f"{BASE}/company/{symbol}/")
    links = [a["href"] for a in BeautifulSoup(page.text, "html.parser").select('#peers a[href^="/market/"]')]
    if not links:
        raise LookupError("no industry classification on Screener for this company")
    res, info = None, None
    for href in reversed(links[-2:]):          # narrowest industry first
        got = client.get(BASE + href)
        parsed = parse_industry(got.text)
        if info is None or len(info["rows"]) < MIN_INDUSTRY:
            res, info = got, parsed
        if len(info["rows"]) >= MIN_INDUSTRY:
            break
    me, peers = choose(info["rows"], symbol)
    caveats = ["P/E uses trailing earnings, so a one-off gain or loss can distort it."]
    if me is None:     # the public page lists the 25 largest companies only
        own = parse_own(page.text, symbol, name)
        me, peers = choose(info["rows"] + [own], symbol)
        caveats.append("This company is smaller than the 25 largest listed in its industry, so its peers are the nearest in size from that list.")
    sizes = sorted(p["market_cap"] for p in peers)
    if me.get("market_cap") and sizes and sizes[len(sizes) // 2] < 0.1 * me["market_cap"]:
        caveats.append("Most listed peers are far smaller, so compare growth rates with care.")
    if len(peers) < 5:
        caveats.append(f"Only {len(peers)} listed peers were found, so one unusual company can move the median.")
    return {"available": True, "industry": info["industry"], "listed": len(info["rows"]), "company": me, "peers": peers,
            "comparison": compare(me, peers, info["industry"]), "caveats": caveats,
            "provenance": res.provenance("Screener.in industry page", 2, "latest reported quarter and current price")}


def parse_own(html: str, symbol: str, name: str) -> dict:
    """Headline ratios from the company's own page, for companies outside the industry page's first 25."""
    soup = BeautifulSoup(html, "html.parser")
    top = {}
    for li in soup.select("#top-ratios li"):
        n, v = li.select_one(".name"), li.select_one(".number")
        if n and v:
            top[re.sub(r"\s+", " ", n.get_text(" ", strip=True)).lower()] = _num(v.get_text())
    return {"symbol": symbol, "name": name, "url": f"{BASE}/company/{symbol}/", "cmp": top.get("current price"),
            "market_cap": top.get("market cap"), "pe": top.get("stock p/e"), "roce": top.get("roce"), "div_yield": top.get("dividend yield")}

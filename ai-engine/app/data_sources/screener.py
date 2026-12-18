"""Screener.in company page connector (India, source class 2: research platform).

Only the public company page is fetched (robots.txt allows /company/<SYMBOL>/; it disallows
?q= search URLs, which we never use). Consolidated figures are preferred; if the consolidated
page has no P&L the standalone page is used. The two bases are never mixed.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .fetcher import client

BASE = "https://www.screener.in"

ROW_ALIASES = {
    # banks / NBFCs use different labels
    "Revenue": "Sales",
    "Financing Profit": "Operating Profit",
    "Financing Margin %": "OPM %",
    "Borrowing": "Borrowings",
}


def _num(text: str):
    t = (text or "").replace(",", "").replace("%", "").replace("₹", "").replace("Cr.", "").strip()
    if t in ("", "-", "--"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ").replace("+", "")).strip()


def _table(soup: BeautifulSoup, section_id: str) -> dict:
    sec = soup.find(id=section_id)
    if not sec:
        return {"periods": [], "rows": {}}
    table = sec.find("table", class_="data-table")
    if not table:
        return {"periods": [], "rows": {}}
    head = table.find("thead")
    periods = [_clean(th.get_text()) for th in head.find_all("th")][1:] if head else []
    rows: dict[str, list] = {}
    body = table.find("tbody") or table
    for tr in body.find_all("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue
        name = _clean(tds[0].get_text())
        if not name:
            continue
        # strip long tooltip text that some rows carry
        name = name.split(" Share of ")[0].strip()
        name = ROW_ALIASES.get(name, name)
        rows[name] = [_num(td.get_text()) for td in tds[1:]]
    return {"periods": periods, "rows": rows}


def _ranges(soup: BeautifulSoup) -> dict:
    out = {}
    for t in soup.select("table.ranges-table"):
        title = _clean(t.find("th").get_text()) if t.find("th") else ""
        vals = {}
        for tr in t.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) == 2:
                vals[_clean(tds[0].get_text()).rstrip(":")] = _num(tds[1].get_text())
        key = {
            "Compounded Sales Growth": "sales_growth",
            "Compounded Profit Growth": "profit_growth",
            "Stock Price CAGR": "price_cagr",
            "Return on Equity": "roe",
        }.get(title, title)
        out[key] = vals
    return out


def _top(soup: BeautifulSoup) -> dict:
    out = {}
    ul = soup.find(id="top-ratios")
    if not ul:
        return out
    for li in ul.find_all("li"):
        name = _clean(li.find(class_="name").get_text()) if li.find(class_="name") else ""
        nums = [_num(s.get_text()) for s in li.find_all(class_="number")]
        if not name:
            continue
        if name == "High / Low" and len(nums) == 2:
            out["high_52w"], out["low_52w"] = nums
            continue
        key = {
            "Market Cap": "market_cap", "Current Price": "price", "Stock P/E": "pe",
            "Book Value": "book_value", "Dividend Yield": "dividend_yield", "ROCE": "roce",
            "ROE": "roe", "Face Value": "face_value",
        }.get(name, re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_"))
        out[key] = nums[0] if nums else None
    return out


def _documents(soup: BeautifulSoup) -> list[dict]:
    docs = []
    for li in soup.select(".annual-reports li"):
        a = li.find("a")
        if a and a.get("href"):
            docs.append({"doc_type": "annual_report", "title": _clean(a.get_text()), "url": a["href"]})
    for li in soup.select(".concalls li"):
        date_div = li.find("div")
        date = _clean(date_div.get_text()) if date_div else ""
        for a in li.find_all("a"):
            label = _clean(a.get_text())
            if a.get("href") and label in ("Transcript", "PPT", "Notes"):
                docs.append({"doc_type": "concall_" + label.lower(), "title": f"Concall {label} {date}",
                             "date": date, "url": a["href"]})
    return docs


def _has_pnl(t: dict) -> bool:
    sales = t["rows"].get("Sales") or []
    return sum(1 for v in sales if v is not None) >= 3


def fetch(symbol: str) -> dict:
    symbol = symbol.upper()
    basis = "consolidated"
    try:
        res = client.get(f"{BASE}/company/{symbol}/consolidated/")
        soup = BeautifulSoup(res.text, "html.parser")
        annual = _table(soup, "profit-loss")
    except RuntimeError as exc:  # e.g. 404: no consolidated page for this company -> use the standalone page
        if "404" not in str(exc):
            raise
        annual = {"rows": {}}
    if not _has_pnl(annual):
        basis = "standalone"
        try:
            res = client.get(f"{BASE}/company/{symbol}/")
        except RuntimeError as exc:
            if "404" in str(exc):
                raise LookupError(f"{symbol} not found on Screener.in - the ticker may have changed or the company delisted") from exc
            raise
        soup = BeautifulSoup(res.text, "html.parser")
        annual = _table(soup, "profit-loss")
    if not _has_pnl(annual):
        raise ValueError(f"No financial statements found on Screener for {symbol}")
    # Companies without subsidiaries show consolidated tables but leave price, market cap and the peer/sector
    # links blank on the consolidated page; those come from the standalone page (one extra request, only then).
    market_soup = soup
    top = _top(soup)
    if basis == "consolidated" and (top.get("price") is None or top.get("market_cap") is None
                                    or not soup.select('#peers a[href^="/market/"]')):
        try:
            market_soup = BeautifulSoup(client.get(f"{BASE}/company/{symbol}/").text, "html.parser")
            top = {**{k: v for k, v in _top(market_soup).items() if v is not None},
                   **{k: v for k, v in top.items() if v is not None}}
        except Exception:  # noqa: BLE001 - keep the consolidated figures without market data
            market_soup = soup

    name_el = soup.select_one("#top h1") or soup.find("h1")
    about_el = soup.select_one(".company-profile .about")
    points_el = soup.select_one(".company-profile .commentary")
    website = None
    for a in soup.select(".company-links a, .company-profile a"):
        href = a.get("href", "")
        if href.startswith("http") and not any(d in href for d in ("screener.in", "bseindia", "nseindia", ".pdf")):
            website = href
            break
    bse_code = None
    m = re.search(r"bseindia\.com/stock-share-price/[^\"']+/(\d{6})/", res.text)
    if m:
        bse_code = m.group(1)
    sector = [_clean(a.get_text()) for a in soup.select('#peers a[href^="/market/"]')] or \
        [_clean(a.get_text()) for a in market_soup.select('#peers a[href^="/market/"]')]
    cid = re.search(r'data-company-id="(\d+)"', res.text)

    return {
        "source": "screener",
        "screener_id": cid.group(1) if cid else None,
        "basis": basis,
        "currency": "INR",
        "unit": "crore",
        "name": _clean(name_el.get_text()) if name_el else symbol,
        "about": _clean(about_el.get_text(" ")) if about_el else "",
        "key_points": _clean(points_el.get_text(" ")) if points_el else "",
        "website": website,
        "bse_code": bse_code,
        "sector": sector[0] if sector else None,
        "industry": sector[-1] if sector else None,
        "top": top,
        "annual": annual,
        "quarterly": _table(soup, "quarters"),
        "balance": _table(soup, "balance-sheet"),
        "cashflow": _table(soup, "cash-flow"),
        "ratios": _table(soup, "ratios"),
        "shareholding": _table(soup, "quarterly-shp"),
        "ranges": _ranges(soup),
        "pros": [_clean(li.get_text()) for li in soup.select(".pros li")],
        "cons": [_clean(li.get_text()) for li in soup.select(".cons li")],
        "documents": _documents(soup),
        "provenance": res.provenance("Screener.in", 2, f"{basis} figures, INR crore"),
    }

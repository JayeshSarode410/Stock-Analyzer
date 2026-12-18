"""Tijori Finance company overview connector (India, source class 2).

robots.txt allows crawling. Only the public overview page is read (no login, no premium data).
Extracts: sector, snapshot bullets, "what to watch" catalysts, forensic checks,
PEG / forward-EPS thesis (bull/base/bear) and key ratios.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .fetcher import client

BASE = "https://www.tijorifinance.com"


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("\xa0", " ")).strip()


def _slug_candidates(name: str) -> list[str]:
    """Tijori slugs are usually '<name>-limited' or '<name>-ltd'; some drop parenthetical words
    ('Dixon Technologies (India) Limited' -> 'dixon-technologies-limited')."""
    low = name.lower().replace("&", "and")
    variants = [low.replace("(", " ").replace(")", " "), re.sub(r"\([^)]*\)", "", low)]
    out: list[str] = []
    for v in variants:
        base = re.sub(r"[^a-z0-9]+", "-", v).strip("-")
        stem = re.sub(r"-(limited|ltd)$", "", base)
        for c in (f"{stem}-limited", f"{stem}-ltd", stem):
            if c and c not in out:
                out.append(c)
    return out


def _parse(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    meta = soup.find("meta", attrs={"name": "description"})
    meta_text = meta.get("content", "") if meta else ""
    m = re.search(r"\(([^)]+)\)", meta_text)
    sector = m.group(1) if m else None

    snapshot = [_clean(li.get_text(" ")) for li in soup.select(".memory_the_read__list li")]
    watch = []
    for li in soup.select(".memory_what_to_watch__list li"):
        watch.append({
            "title": _clean(li.select_one(".memory_watch__title").get_text()) if li.select_one(".memory_watch__title") else "",
            "window": _clean(li.select_one(".memory_watch__window").get_text()) if li.select_one(".memory_watch__window") else "",
            "detail": _clean(li.select_one(".memory_watch__body").get_text()) if li.select_one(".memory_watch__body") else "",
        })
    updated = soup.select_one(".memory_card__updated_date")

    forensics = []
    for icon in soup.select(".circle_tick"):
        li = icon.find_parent("li")
        if not li:
            continue
        h4, p = li.find("h4"), li.find("p")
        if not h4:
            continue
        circle = icon.find("circle")
        fill = (circle.get("fill") if circle else "") or ""
        status = {"#3BB87A": "positive", "#FF423D": "negative"}.get(fill.upper(), "neutral")
        forensics.append({"check": _clean(h4.get_text()), "status": status, "detail": _clean(p.get_text()) if p else ""})

    thesis_texts = []
    for p in soup.select(".peg-popover__desc_text"):
        txt = _clean(p.get_text(" "))
        if txt and txt not in thesis_texts:
            thesis_texts.append(txt)
    thesis = max(thesis_texts, key=len) if thesis_texts else ""

    ratios = {}
    for box in soup.select(".company_details_box"):
        title = box.select_one(".company_details_title")
        value = box.select_one(".company_details_value")
        if title and value:
            ratios[_clean(title.get_text())] = _clean(value.get_text())
    for f in soup.select(".custom_ratio"):
        n, v = f.select_one(".custom_ratio__field_name"), f.select_one(".custom_ratio__field_value")
        if n and v:
            ratios[_clean(n.get_text())] = _clean(v.get_text())

    peg = None
    for k, v in ratios.items():
        if k.startswith("PEG"):
            mm = re.search(r"[-\d.]+", v)
            peg = float(mm.group()) if mm else None
    pe = None
    mm = re.search(r"[-\d.]+", ratios.get("P/E", "") or "")
    if mm:
        try:
            pe = float(mm.group())
        except ValueError:
            pe = None
    fwd_eps_cagr = (pe / peg / 100.0) if (pe and peg and peg > 0) else None

    def scen(label: str) -> str | None:
        mm = re.search(label + r" case[^.]*\.([^.]*\.)?", thesis, re.I)
        return _clean(mm.group(0)) if mm else None

    return {
        "sector": sector,
        "description": meta_text,
        "snapshot": snapshot,
        "snapshot_updated": _clean(updated.get_text()) if updated else None,
        "what_to_watch": watch,
        "forensics": forensics,
        "thesis": thesis,
        "scenarios": {"base": scen("Base"), "bull": scen("Bull"), "bear": scen("Bear")},
        "ratios": ratios,
        "peg": peg,
        "forward_eps_cagr": fwd_eps_cagr,
    }


_STOP = {"limited", "ltd", "the", "and", "of", "india", "co", "company", "corporation", "corpn"}


def _tokens(text: str) -> list[str]:
    toks = [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]
    merged: list[str] = []
    for t in toks:  # "s j s enterprises" -> "sjs enterprises"
        if len(t) == 1 and merged and len(merged[-1]) <= 3 and merged[-1].isalpha() and not merged[-1] in _STOP:
            merged[-1] += t
        else:
            merged.append(t)
    return [t for t in merged if t not in _STOP]


def _sitemap_slugs() -> list[str]:
    """Company slugs from Tijori's public sitemap (robots.txt lists it), cached for 3 days."""
    import time

    from ..config import DATA_DIR

    path = DATA_DIR / "tijori_companies.txt"
    if path.exists() and time.time() - path.stat().st_mtime < 3 * 24 * 3600:
        return path.read_text(encoding="utf-8").split()
    try:
        res = client.get(f"{BASE}/sitemap.xml", timeout=120, retries=1)
        slugs = sorted(set(re.findall(r"<loc>https://www\.tijorifinance\.com/company/([^/<]+)/</loc>", res.text)))
        if slugs:
            path.write_text(" ".join(slugs), encoding="utf-8")
            return slugs
    except Exception:  # noqa: BLE001
        pass
    return path.read_text(encoding="utf-8").split() if path.exists() else []


def _sitemap_candidates(company_name: str, limit: int = 3) -> list[str]:
    name_toks = _tokens(company_name)
    if not name_toks:
        return []
    scored = []
    for slug in _sitemap_slugs():
        st = _tokens(slug.replace("-", " "))
        if not st or st[0] != name_toks[0]:
            continue
        overlap = len(set(name_toks) & set(st)) / max(len(set(name_toks)), len(set(st)))
        if overlap >= 0.5:
            scored.append((overlap, slug))
    scored.sort(reverse=True)
    return [s for _, s in scored[:limit]]


def _company_details(html: str) -> dict:
    """The page's own identity block; other JSON on the page (peers, indices) also has 'symbol' keys."""
    import json

    m = re.search(r'<script id="company_details_data" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except ValueError:
        return {}


def fetch(company_name: str, ticker: str | None = None) -> dict:
    """Find the company's Tijori page: likely slugs first, then the sitemap. When a ticker is given,
    the page's embedded NSE symbol must match it, so a similarly named company is never used."""
    last_err = None
    tried: set[str] = set()
    for source, slugs in (("guess", _slug_candidates(company_name)), ("sitemap", None)):
        if slugs is None:
            slugs = _sitemap_candidates(company_name)
        for slug in slugs:
            if slug in tried:
                continue
            tried.add(slug)
            try:
                res = client.get(f"{BASE}/company/{slug}/")
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                continue
            if "/company/" not in res.final_url:  # unknown slugs redirect to the home page
                continue
            details = _company_details(res.text)
            sym = str(details.get("symbol") or "").upper()
            if ticker and sym and sym != ticker.upper():
                continue  # a different company with a similar name
            data = _parse(res.text)
            data["tijori_id"] = details.get("company_id")
            data["tijori_symbol"] = sym or None
            data["matched_via"] = source
            data["provenance"] = res.provenance("Tijori Finance", 2, "public overview page")
            return data
    raise LookupError(f"Tijori page not found for '{company_name}'" + (f" ({last_err})" if last_err else ""))

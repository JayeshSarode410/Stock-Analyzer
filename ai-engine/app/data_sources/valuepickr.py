"""ValuePickr forum connector (source class 3: investor community).

robots.txt disallows /search, so threads are discovered from the public sitemap and matched to
the company name. Topic JSON (/t/<slug>/<id>.json) is allowed. Content is treated as
secondary, opinion-grade evidence.
"""
from __future__ import annotations

import re
import time
from html import unescape

from ..config import DATA_DIR
from .fetcher import client

BASE = "https://forum.valuepickr.com"
SITEMAPS = ["sitemap_1.xml", "sitemap_recent.xml"]
STOP = {"limited", "ltd", "the", "and", "of", "co", "company", "corporation", "corp", "india", "industries",
        "inc", "plc", "&"}


def _index() -> list[tuple[str, int]]:
    path = DATA_DIR / "valuepickr_topics.txt"
    if path.exists() and time.time() - path.stat().st_mtime < 3 * 24 * 3600:
        lines = path.read_text(encoding="utf-8").splitlines()
    else:
        urls: list[str] = []
        for sm in SITEMAPS:
            try:
                res = client.get(f"{BASE}/{sm}", timeout=40)
                urls += re.findall(r"<loc>\s*(https://forum\.valuepickr\.com/t/[^<\s]+)\s*</loc>", res.text)
            except Exception:  # noqa: BLE001
                continue
        lines = sorted(set(urls))
        if lines:
            path.write_text("\n".join(lines), encoding="utf-8")
        elif path.exists():
            lines = path.read_text(encoding="utf-8").splitlines()
    out = []
    for u in lines:
        m = re.search(r"/t/([^/]+)/(\d+)", u)
        if m:
            out.append((m.group(1), int(m.group(2))))
    return out


def _tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", s.lower()) if t and t not in STOP]


def find_topic(company_name: str, ticker: str | None = None) -> tuple[str, int] | None:
    name_toks = _tokens(company_name)
    if not name_toks:
        return None
    best, best_score = None, 0.0
    for slug, tid in _index():
        stoks = slug.split("-")
        if name_toks[0] not in stoks[:3] and (not ticker or ticker.lower() not in stoks[:2]):
            continue
        hit = sum(1 for t in name_toks if t in stoks) / len(name_toks)
        if ticker and ticker.lower() in stoks:
            hit += 0.3
        # prefer dedicated threads (short slugs starting with the name)
        if stoks[0] == name_toks[0]:
            hit += 0.2
        if hit > best_score:
            best, best_score = (slug, tid), hit
    return best if best_score >= 0.7 else None


def _text(html: str) -> str:
    txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.S)
    txt = re.sub(r"<br\s*/?>|</p>", "\n", txt)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"[ \t]+", " ", unescape(txt)).strip()


def fetch(company_name: str, ticker: str | None = None, max_posts: int = 25) -> dict:
    topic = find_topic(company_name, ticker)
    if not topic:
        raise LookupError(f"No ValuePickr thread matched '{company_name}'")
    slug, tid = topic
    first = client.get(f"{BASE}/t/{slug}/{tid}.json")
    meta = first.json()
    posts_count = meta.get("posts_count", 0)
    posts = meta.get("post_stream", {}).get("posts", [])
    if posts_count > len(posts):
        try:
            tail = client.get(f"{BASE}/t/{slug}/{tid}/{posts_count}.json").json()
            posts = tail.get("post_stream", {}).get("posts", []) or posts
        except Exception:  # noqa: BLE001
            pass
    recent = sorted(posts, key=lambda p: p.get("created_at", ""), reverse=True)[:max_posts]
    first_post = (meta.get("post_stream", {}).get("posts") or [{}])[0]
    return {
        "topic_id": tid,
        "title": meta.get("title"),
        "url": f"{BASE}/t/{slug}/{tid}",
        "posts_count": posts_count,
        "views": meta.get("views"),
        "like_count": meta.get("like_count"),
        "created_at": meta.get("created_at"),
        "last_posted_at": meta.get("last_posted_at"),
        "thesis_post": _text(first_post.get("cooked", ""))[:4000],
        "recent_posts": [{
            "post_number": p.get("post_number"),
            "created_at": p.get("created_at"),
            "likes": next((a.get("count", 0) for a in p.get("actions_summary", []) if a.get("id") == 2), 0),
            "text": _text(p.get("cooked", ""))[:2500],
            "url": f"{BASE}/t/{slug}/{tid}/{p.get('post_number')}",
        } for p in recent],
        "provenance": first.provenance("ValuePickr Forum", 3, "community discussion - opinion grade"),
    }

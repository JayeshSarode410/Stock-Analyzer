"""Polite HTTP client for permitted public sources.

* honours robots.txt for every host (cached per host)
* enforces a minimum delay between requests to the same host
* never sends credentials or cookies and never retries around 401/403 (no access-control bypass)
* records provenance (url, retrieval time, sha256) for every successful fetch
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from ..config import settings

log = logging.getLogger("http")

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)


class AccessNotPermitted(Exception):
    """Raised when robots.txt disallows a URL or the server refuses access."""


class FetchResult:
    def __init__(self, url: str, final_url: str, status: int, text: str, content: bytes):
        self.url = url
        self.final_url = final_url
        self.status = status
        self.text = text
        self.content = content
        self.retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.sha256 = hashlib.sha256(content).hexdigest()

    def provenance(self, source: str, source_class: int, note: str = "") -> dict:
        return {
            "source": source,
            "source_class": source_class,  # 1 official, 2 research platform, 3 news/community, 4 user
            "url": self.final_url,
            "retrieved_at": self.retrieved_at,
            "content_hash": self.sha256,
            "note": note,
        }

    def json(self):
        import json

        return json.loads(self.text)


class Robots:
    """Minimal robots.txt evaluator for the generic ('*') group with Google-style wildcards.

    Python's urllib.robotparser ignores '*' and '$' inside paths, which would wrongly allow
    rules such as 'Disallow: /*?q='. Longest matching rule wins; Allow wins ties.
    """

    def __init__(self, text: str):
        self.rules: list[tuple[bool, re.Pattern, int]] = []
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        last_was_agent = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, _, val = line.partition(":")
            key, val = key.strip().lower(), val.strip()
            if key == "user-agent":
                if not last_was_agent and agents:
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(val.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                last_was_agent = False
                if val:
                    rules.append((key == "allow", val))
        if agents:
            groups.append((agents, rules))
        for ags, rs in groups:
            if "*" in ags:
                for allow, path in rs:
                    self.rules.append((allow, self._compile(path), len(path)))

    @staticmethod
    def _compile(path: str) -> re.Pattern:
        anchored = path.endswith("$")
        body = re.escape(path[:-1] if anchored else path).replace(r"\*", ".*")
        return re.compile("^" + body + ("$" if anchored else ""))

    def can_fetch(self, path_and_query: str) -> bool:
        best_len, verdict = -1, True
        for allow, pattern, length in self.rules:
            if pattern.match(path_and_query) and (length > best_len or (length == best_len and allow)):
                best_len, verdict = length, allow
        return verdict


class PoliteClient:
    def __init__(self) -> None:
        self._robots: dict[str, "Robots | None"] = {}
        self._last: dict[str, float] = {}
        self._interval: dict[str, float] = {}  # per-host gap; grows when a site says "too many requests"
        self._lock = threading.Lock()
        self._client = httpx.Client(follow_redirects=True, timeout=25.0, http2=False)

    # -- robots -------------------------------------------------------------------
    def _robots_for(self, url: str, ua: str):
        p = urlparse(url)
        host = f"{p.scheme}://{p.netloc}"
        if host not in self._robots:
            try:
                r = self._client.get(host + "/robots.txt", headers={"User-Agent": ua}, timeout=10)
                # 4xx (no robots file) -> everything allowed
                self._robots[host] = Robots(r.text if r.status_code == 200 else "")
            except Exception:  # noqa: BLE001
                log.warning("robots.txt unreachable for %s; treating as allowed", host)
                self._robots[host] = None
        return self._robots[host]

    def allowed(self, url: str, ua: str = BROWSER_UA) -> bool:
        rules = self._robots_for(url, ua)
        if rules is None:
            return True
        p = urlparse(url)
        return rules.can_fetch(p.path + (("?" + p.query) if p.query else ""))

    # -- rate limiting -------------------------------------------------------------
    def _wait_turn(self, url: str) -> None:
        host = urlparse(url).netloc
        with self._lock:
            last = self._last.get(host, 0.0)
            gap = self._interval.get(host, settings.SCRAPE_MIN_INTERVAL_SEC)
            wait = gap - (time.monotonic() - last)
            self._last[host] = time.monotonic() + max(0.0, wait)
        if wait > 0:
            time.sleep(wait)

    # -- fetch --------------------------------------------------------------------
    def get(self, url: str, *, ua: str = BROWSER_UA, headers: dict | None = None,
            retries: int = 2, timeout: float = 25.0, check_robots: bool = True) -> FetchResult:
        if check_robots and not self.allowed(url, ua):
            raise AccessNotPermitted(f"robots.txt disallows {url}")
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            self._wait_turn(url)
            try:
                r = self._client.get(url, headers={"User-Agent": ua, "Accept-Language": "en-IN,en;q=0.9",
                                                   **(headers or {})}, timeout=timeout)
            except httpx.HTTPError as exc:
                last_exc = exc
                time.sleep(1.0 * (attempt + 1))
                continue
            if r.status_code in (401, 403):
                raise AccessNotPermitted(f"{url} returned {r.status_code}; not retrying (access controlled)")
            host = urlparse(url).netloc
            if r.status_code == 429:
                # The site asked us to slow down: honour Retry-After and double this host's gap (max 15 s).
                try:
                    retry_after = float(r.headers.get("Retry-After", ""))
                except ValueError:
                    retry_after = 0.0
                with self._lock:
                    self._interval[host] = min(15.0, max(settings.SCRAPE_MIN_INTERVAL_SEC, self._interval.get(host, 0)) * 2)
                log.warning("%s rate-limited us; gap now %.1fs", host, self._interval[host])
                last_exc = RuntimeError(f"HTTP 429 for {url}")
                time.sleep(min(60.0, max(retry_after, 5.0 * (attempt + 1))))
                continue
            if r.status_code >= 500:
                last_exc = RuntimeError(f"HTTP {r.status_code} for {url}")
                time.sleep(2.0 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code} for {url}")
            if host in self._interval:  # recover slowly towards the normal gap after successes
                with self._lock:
                    g = self._interval[host] * 0.95
                    if g <= settings.SCRAPE_MIN_INTERVAL_SEC:
                        self._interval.pop(host, None)
                    else:
                        self._interval[host] = g
            return FetchResult(url, str(r.url), r.status_code, r.text, r.content)
        raise last_exc or RuntimeError(f"failed to fetch {url}")


client = PoliteClient()

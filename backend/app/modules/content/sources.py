"""Shared retrieval of reference text for generation and verification.

Generation and verification read the same plain-text rendering of a Wikipedia
article, so an excerpt copied during generation can be found again when the
API re-checks it. Responses are cached briefly in process memory.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "MajaFeedRefresh/2.0 (https://majaa-production.up.railway.app; content verification)"
CACHE_TTL_SECONDS = 900.0
CACHE_MAX_ENTRIES = 256
_WIKI_HOST = re.compile(r"^([a-z\-]{2,12})(?:\.m)?\.wikipedia\.org$")

_cache: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()
# Parallel pools share a few connections so the source does not drop them.
_gate = threading.BoundedSemaphore(8)


def cache_get(key: str) -> Any | None:
    with _lock:
        hit = _cache.get(key)
        if hit is None:
            return None
        if time.monotonic() - hit[0] > CACHE_TTL_SECONDS:
            _cache.pop(key, None)
            return None
        return hit[1]


def cache_put(key: str, value: Any) -> None:
    with _lock:
        if len(_cache) >= CACHE_MAX_ENTRIES:
            oldest = min(_cache, key=lambda item: _cache[item][0])
            _cache.pop(oldest, None)
        _cache[key] = (time.monotonic(), value)


def clear_cache() -> None:
    with _lock:
        _cache.clear()
        _failed.clear()


FAILURE_TTL_SECONDS = 20.0
_failed: dict[str, float] = {}


def recently_failed(key: str) -> bool:
    with _lock:
        at = _failed.get(key)
        return at is not None and time.monotonic() - at < FAILURE_TTL_SECONDS


def mark_failed(key: str) -> None:
    with _lock:
        if len(_failed) >= CACHE_MAX_ENTRIES:
            _failed.clear()
        _failed[key] = time.monotonic()


async def prefetch(urls: list[str], fetch: Any, *, limit: int = 40, deadline: float = 25.0) -> None:
    """Warm the cache off the event loop, a few sources at a time."""
    import asyncio

    gate = asyncio.Semaphore(4)

    async def one(url: str) -> None:
        async with gate:
            await asyncio.to_thread(fetch, url)

    wanted = list(dict.fromkeys(u for u in urls if u))[:limit]
    if wanted:
        try:
            await asyncio.wait_for(asyncio.gather(*(one(u) for u in wanted), return_exceptions=True), deadline)
        except TimeoutError:
            pass


def get_json(url: str, params: dict[str, Any] | None = None, *, timeout: float = 10.0, attempts: int = 2) -> Any | None:
    """GET JSON with a short bounded retry. Returns None when the source is unavailable."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    cached = cache_get(url)
    if cached is not None:
        return cached
    for attempt in range(max(1, attempts)):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with _gate, urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed Wikimedia hosts
                payload = json.loads(response.read(6_000_000).decode("utf-8", errors="replace"))
            cache_put(url, payload)
            return payload
        except urllib.error.HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504}:
                return None
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = min(5.0, float(retry_after)) if retry_after and retry_after.isdigit() else 0.8 * (attempt + 1)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError, http.client.HTTPException):
            delay = 0.5 * (attempt + 1)
        if attempt + 1 < attempts:
            time.sleep(delay)
    return None


def wiki_api(language: str = "en") -> str:
    return f"https://{language}.wikipedia.org/w/api.php"


def wiki_url(title: str, language: str = "en") -> str:
    return f"https://{language}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe="_()',!:-")


def parse_wiki_url(url: str) -> tuple[str, str] | None:
    """Return (language, title) for a Wikipedia article URL."""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return None
    match = _WIKI_HOST.match((parsed.hostname or "").lower())
    if not match or not parsed.path.startswith("/wiki/"):
        return None
    title = urllib.parse.unquote(parsed.path[len("/wiki/"):]).replace("_", " ").strip()
    return (match.group(1), title) if title else None


def is_reference_source(url: str | None) -> bool:
    """Encyclopedic references describe lasting facts and are not news trends."""
    if not url:
        return False
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == name or host.endswith("." + name) for name in ("wikipedia.org", "britannica.com", "wikidata.org"))


def clean_extract(text: str) -> str:
    """Drop section headings and collapse whitespace."""
    lines = [line.strip() for line in (text or "").splitlines()]
    return " ".join(" ".join(line for line in lines if line and not re.fullmatch(r"=+.*=+", line)).split())


def wiki_extract(title: str, language: str = "en", *, timeout: float = 10.0) -> dict[str, Any] | None:
    """Full plain-text extract of one article."""
    payload = get_json(
        wiki_api(language),
        {
            "action": "query",
            "format": "json",
            "formatversion": 2,
            "redirects": 1,
            "prop": "extracts|pageprops",
            "explaintext": 1,
            "exsectionformat": "wiki",
            "titles": title,
        },
        timeout=timeout,
    )
    pages = ((payload or {}).get("query") or {}).get("pages") or []
    if not pages or pages[0].get("missing"):
        return None
    page = pages[0]
    raw = str(page.get("extract") or "")
    if not raw.strip():
        return None
    props = page.get("pageprops") or {}
    return {
        "title": page.get("title") or title,
        "raw": raw,
        "text": clean_extract(raw),
        "disambiguation": "disambiguation" in props,
        "wikidata": props.get("wikibase_item"),
    }


def wiki_text_for_url(url: str, *, timeout: float = 8.0) -> str | None:
    parsed = parse_wiki_url(url)
    if parsed is None:
        return None
    article = wiki_extract(parsed[1], parsed[0], timeout=timeout)
    return article["text"] if article else None


def wiki_hindi_title(title: str, *, timeout: float = 6.0) -> str | None:
    """Title of the Hindi Wikipedia article linked from an English article."""
    title = " ".join((title or "").split())
    if not title or len(title) > 80 or "|" in title:
        return None
    payload = get_json(wiki_api(), {"action": "query", "format": "json", "formatversion": 2, "redirects": 1,
                                    "prop": "langlinks|pageprops", "ppprop": "disambiguation", "lllang": "hi",
                                    "titles": title[:1].upper() + title[1:]}, timeout=timeout, attempts=1)
    pages = ((payload or {}).get("query") or {}).get("pages") or []
    if not pages or "disambiguation" in (pages[0].get("pageprops") or {}):
        return None
    links = pages[0].get("langlinks") or []
    return re.sub(r"\s*\([^)]*\)\s*$", "", links[0]["title"]).strip() if links else None

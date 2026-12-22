"""Pull current India headlines into category trend files before a feed refresh.

Headlines are topic signals only — agents write original polls/quizzes. Quizzes still
need verified facts; RSS rows default to opinion/debate angles.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from scripts.content_gen.catalog import TRENDS_DIR, _parse_expires_at
from scripts.content_gen.taxonomy import ONBOARDING_SLUGS, normalize_slug

USER_AGENT = "MajaFeedRefresh/1.0 (+https://majaa-production.up.railway.app)"
MAX_AGE = timedelta(hours=72)
TREND_TTL = timedelta(hours=36)
MAX_TRENDS = 8
MAX_TOPIC_LEN = 140

# Public publisher RSS — headlines only, never article bodies.
CATEGORY_FEEDS: dict[str, tuple[str, ...]] = {
    "cricket": (
        "https://www.espncricinfo.com/rss/content/story/feeds/6.xml",
        "https://feeds.bbci.co.uk/sport/cricket/rss.xml",
        "https://indianexpress.com/section/sports/cricket/feed/",
        "https://www.hindustantimes.com/feeds/rss/cricket/rssfeed.xml",
    ),
    "football": (
        "https://feeds.bbci.co.uk/sport/football/rss.xml",
        "https://indianexpress.com/section/sports/football/feed/",
        "https://www.hindustantimes.com/feeds/rss/sports/football/rssfeed.xml",
    ),
    "bollywood": (
        "https://www.bollywoodhungama.com/rss/news.xml",
        "https://indianexpress.com/section/entertainment/bollywood/feed/",
    ),
    "tv-serials": (
        "https://indianexpress.com/section/entertainment/television/feed/",
        "https://www.hindustantimes.com/feeds/rss/entertainment/tv/rssfeed.xml",
    ),
    "kpop": (
        "https://www.soompi.com/feed",
        "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml",
    ),
    "indian-foods": (
        "https://indianexpress.com/section/lifestyle/food-wine/feed/",
        "https://www.hindustantimes.com/feeds/rss/lifestyle/food/rssfeed.xml",
    ),
    "general-knowledge": (
        "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml",
        "https://indianexpress.com/section/india/feed/",
    ),
    "boys-girls": (
        "https://indianexpress.com/section/lifestyle/feelings/feed/",
        "https://feeds.bbci.co.uk/news/health/rss.xml",
    ),
}

CATEGORY_HINTS: dict[str, tuple[str, ...]] = {
    "cricket": ("cricket", "ipl", "bcci", "test match", "odi", "t20", "wicket", "kohli", "rohit", "bumrah"),
    "football": ("football", "isl", "fifa", "premier league", "messi", "ronaldo", "sunil chhetri"),
    "bollywood": ("bollywood", "box office", "trailer", "actor", "actress", "film", "movie"),
    "tv-serials": ("serial", "tv show", "television", "star plus", "colors", "sony tv", "episode"),
    "kpop": ("k-pop", "kpop", "bts", "blackpink", "idol", "comeback"),
    "indian-foods": ("food", "recipe", "restaurant", "thali", "biryani", "street food", "chef"),
    "general-knowledge": ("india", "indian", "delhi", "mumbai", "isro", "budget", "election"),
    "boys-girls": ("dating", "relationship", "couple", "gen z", "college", "friendship"),
}

_SOURCE_SUFFIX = re.compile(r"\s+[-|]\s+[^-|]{2,40}$")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_URL_RE = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
_TRAILER_RE = re.compile(r"(?i)\b(trailer|teaser|video song|promo)\b")
_TRAILER_TAIL_RE = re.compile(
    r"(?i)(?:\s*[-:|]\s*)?(?:official\s+|new\s+|movie\s+|film\s+)?(?:trailer|teaser|promo|video song)\b.*$"
)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def youtube_id(url: str) -> str | None:
    """Validate a YouTube URL before giving its ID to the mobile embed player."""
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in {"https", "http"} or parsed.username or parsed.password or parsed.port:
            return None
    except ValueError:
        return None
    parts = parsed.path.strip("/").split("/")
    if parsed.hostname == "youtu.be" and len(parts) == 1:
        video_id = parts[0]
    elif parsed.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            video_id = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
        elif len(parts) == 2 and parts[0] in {"embed", "shorts"}:
            video_id = parts[1]
        else:
            return None
    else:
        return None
    return video_id if _VIDEO_ID_RE.fullmatch(video_id) else None


def parse_rss_items(xml_text: str) -> list[dict[str, str]]:
    """Return title/link/pubDate dicts from RSS or Atom."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items: list[dict[str, str]] = []
    for node in root.iter():
        if _strip_ns(node.tag) not in {"item", "entry"}:
            continue
        title = ""
        link = ""
        published = ""
        description = ""
        for child in list(node):
            name = _strip_ns(child.tag)
            text = (child.text or "").strip()
            if name == "title" and text:
                title = text
            elif name == "link":
                link = text or (child.attrib.get("href") or "")
            elif name in {"pubDate", "published", "updated", "date"} and text:
                published = text
            elif name in {"description", "summary", "content"} and (text or child.attrib.get("url")):
                description = text or description
                if child.attrib.get("url") and "http" in child.attrib.get("url", ""):
                    description = f"{description} {child.attrib['url']}"
            elif name in {"enclosure", "content", "thumbnail"} and child.attrib.get("url"):
                description = f"{description} {child.attrib['url']}"
        if title:
            items.append({"title": title, "link": link, "published": published, "description": description})
    return items


def _parse_published(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except ValueError:
        return None


def clean_headline(title: str) -> str:
    text = re.sub(r"\s+", " ", (title or "").strip())
    text = _SOURCE_SUFFIX.sub("", text).strip()
    return text


def _trend_id(slug: str, topic: str) -> str:
    digest = hashlib.sha1(f"{slug}:{topic.lower()}".encode()).hexdigest()[:12]
    return f"rss-{slug}-{digest}"


def headline_matches(slug: str, topic: str) -> bool:
    hints = CATEGORY_HINTS.get(slug) or ()
    if not hints:
        return True
    blob = topic.lower()
    # Dedicated category feeds can pass through; mixed India/entertainment feeds need a hint.
    if slug in {"cricket", "bollywood", "football", "tv-serials", "kpop", "indian-foods", "boys-girls"}:
        return True
    return any(hint in blob for hint in hints)


def trends_from_headlines(
    slug: str,
    headlines: list[dict[str, str]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    from app.modules.content.lifecycle import topic_expiry, topic_key

    out: list[dict[str, Any]] = []
    seen: list[set[str]] = []
    for row in headlines:
        topic = clean_headline(row.get("title") or "")
        if len(topic) < 18 or len(topic) > MAX_TOPIC_LEN:
            continue
        published = _parse_published(row.get("published") or "")
        if published is not None and now - published > MAX_AGE:
            continue
        if not headline_matches(slug, topic):
            continue
        blob = " ".join([row.get("title") or "", row.get("link") or "", row.get("description") or ""])
        video_id = next(
            (video for url in _URL_RE.findall(blob) if (video := youtube_id(url.rstrip(".,)")))),
            None,
        )
        key = _NON_ALNUM.sub(" ", topic.lower()).strip()
        tokens = {tok for tok in key.split() if len(tok) > 2}
        if not key or any(tokens and other and len(tokens & other) / len(tokens | other) >= 0.7 for other in seen):
            continue
        seen.append(tokens)
        anchor = published or now
        expiry = topic_expiry(slug, discovered_at=now, source_published_at=anchor)
        if expiry is not None and expiry <= now:
            continue
        expires = (expiry or (now + TREND_TTL)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        out.append(
            {
                "trendId": _trend_id(slug, topic),
                "topicKey": topic_key(slug, topic),
                "topic": topic,
                "sourceReference": row.get("link") or "",
                "sourcePublishedAt": published.isoformat().replace("+00:00", "Z") if published else None,
                "discoveredAt": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "contentClass": "trending",
                "topicStatus": "ACTIVE",
                "trendScore": max(40, 90 - len(out) * 4),
                "freshness": "live",
                "indiaRelevance": 90,
                "eventStatus": "live",
                "facts": [topic],
                "allowedAngles": ["opinion", "debate", "which", "hot"],
                "sourceConfidence": "medium",
                "expiresAt": expires,
                "context": topic,
                "source": "rss",
                **(
                    {"videoUrl": f"https://www.youtube.com/watch?v={video_id}"}
                    if video_id
                    else {}
                ),
            }
        )
        if len(out) >= MAX_TRENDS:
            break
    return out


def fetch_feed(url: str, *, timeout: float = 12.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml"})
    with urllib.request.urlopen(request, timeout=timeout) as res:
        return res.read().decode("utf-8", errors="replace")


def _keep_manual(rows: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("source") or "") == "rss":
            continue
        expires = _parse_expires_at(str(row.get("expiresAt") or "") or None)
        if expires is not None and expires <= now:
            continue
        kept.append(row)
    return kept


def _row_active(row: dict[str, Any], now: datetime) -> bool:
    if str(row.get("topicStatus") or "") in {"EXPIRED", "INVALIDATED", "ARCHIVED"}:
        return False
    expires = _parse_expires_at(str(row.get("expiresAt") or "") or None)
    return expires is None or expires > now


def _merge_rss(previous: list[dict[str, Any]], fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep still-valid earlier RSS topics and preserve their first discovery time."""
    merged: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for row in previous:
        key = str(row.get("topicKey") or row.get("trendId") or row.get("topic") or "")
        by_key[key] = dict(row)
    for row in fresh:
        key = str(row.get("topicKey") or row.get("trendId") or row.get("topic") or "")
        old = by_key.get(key)
        item = dict(row)
        if old and old.get("discoveredAt"):
            item["discoveredAt"] = old["discoveredAt"]
        by_key[key] = item
    merged.extend(by_key.values())
    return merged[: MAX_TRENDS * 2]


def _append_history(root: Path, slug: str, rows: list[dict[str, Any]], now: datetime) -> None:
    folder = root / "_history"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug}.json"
    history: list[dict[str, Any]] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            history = [row for row in (loaded.get("history") or []) if isinstance(row, dict)]
        except (OSError, json.JSONDecodeError):
            history = []
    known = {(str(row.get("topic") or ""), str(row.get("sourceReference") or "")) for row in history}
    stamp = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    for row in rows:
        topic = str(row.get("topic") or "").strip()
        ref = str(row.get("sourceReference") or "")
        if not topic or (topic, ref) in known:
            continue
        known.add((topic, ref))
        history.append(
            {
                "topicKey": row.get("topicKey"),
                "topic": topic,
                "sourceReference": ref,
                "sourcePublishedAt": row.get("sourcePublishedAt"),
                "observedAt": stamp,
                "expiresAt": row.get("expiresAt"),
                "source": row.get("source"),
            }
        )
    path.write_text(
        json.dumps({"category": normalize_slug(slug), "history": history}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def refresh_live_trends(
    *,
    folder: Path | None = None,
    now: datetime | None = None,
    fetch=fetch_feed,
) -> dict[str, int]:
    """Rewrite category trend files with fresh RSS headlines. Returns counts per slug."""
    now = now or datetime.now(UTC)
    root = folder or TRENDS_DIR
    root.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    news_slugs = [slug for slug in ONBOARDING_SLUGS if slug in CATEGORY_FEEDS]
    for slug in news_slugs:
        headlines: list[dict[str, str]] = []
        for url in CATEGORY_FEEDS[slug]:
            try:
                xml_text = fetch(url)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                continue
            headlines.extend(parse_rss_items(xml_text))
        rss_rows = trends_from_headlines(slug, headlines, now=now)
        path = root / f"{slug}.json"
        existing: list[dict[str, Any]] = []
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                existing = [row for row in (data.get("trends") or []) if isinstance(row, dict)]
            except (OSError, json.JSONDecodeError):
                existing = []
        previous_rss = [
            row
            for row in existing
            if str(row.get("source") or "") == "rss" and _row_active(row, now)
        ]
        merged = _keep_manual(existing, now) + _merge_rss(previous_rss, rss_rows)
        payload = {
            "category": normalize_slug(slug),
            "updatedAt": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "trends": merged,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _append_history(root, slug, [*existing, *rss_rows], now)
        counts[slug] = len([row for row in merged if row.get("source") == "rss"])
    return counts


def trailer_title(topic: str) -> str:
    """Short movie or show name from a trailer headline."""
    text = _TRAILER_TAIL_RE.sub("", topic or "").strip(" -|:\"'")
    text = text.split(":")[0].strip(" -|:\"'")
    return (text or topic).strip()[:42]


def trailer_polls(*, folder: Path | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """Current trailer polls with a playable video URL — EN + HI, short TTL."""
    from scripts.content_gen.catalog import load_trends, trends_for

    now = now or datetime.now(UTC)
    expires = (now + TREND_TTL).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    out: list[dict[str, Any]] = []
    seen_videos: set[str] = set()
    by_slug = load_trends(folder)
    for slug in ("bollywood", "tv-serials", "kpop"):
        rows = trends_for(slug, folder=folder, now=now, rows=by_slug.get(slug))
        for row in rows:
            topic = str(row.get("topic") or "").strip()
            video_id = youtube_id(str(row.get("videoUrl") or "").strip())
            if not topic or not video_id or video_id in seen_videos or not _TRAILER_RE.search(topic):
                continue
            seen_videos.add(video_id)
            title = trailer_title(topic)
            video = f"https://www.youtube.com/watch?v={video_id}"
            metadata = {
                "conceptKey": f"trailer:{video_id}",
                "contentClass": "trending",
                "sourceReference": row.get("sourceReference") or video,
                "topicName": topic,
                "topicKey": row.get("topicKey"),
                "qualityScore": 0.8,
            }
            out.append(
                {
                    **metadata,
                    "categorySlug": slug,
                    "type": "pulse",
                    "tags": ["poll"],
                    "scoringMode": "none",
                    "contentFormat": "poll",
                    "contentType": "opinion",
                    "prompt": f"Did you like the '{title}' trailer?",
                    "options": ["Loved it!", "Not for me"],
                    "contentLang": "en",
                    "promptVideoUrl": video,
                    "endsAt": str(row.get("expiresAt") or expires),
                }
            )
            out.append(
                {
                    **metadata,
                    "categorySlug": slug,
                    "type": "pulse",
                    "tags": ["poll"],
                    "scoringMode": "none",
                    "contentFormat": "poll",
                    "contentType": "opinion",
                    "prompt": f"क्या आपको '{title}' का ट्रेलर पसंद आया?",
                    "options": ["बहुत पसंद आया", "मेरे लिए नहीं"],
                    "contentLang": "hi",
                    "promptVideoUrl": video,
                    "endsAt": str(row.get("expiresAt") or expires),
                }
            )
            if sum(1 for item in out if item["contentLang"] == "en") >= 4:
                return out
    return out

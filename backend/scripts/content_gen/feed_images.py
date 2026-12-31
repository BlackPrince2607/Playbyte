"""Retrieve, check and prepare subject-matched images for feed cards.

Images come only from the lead image that Wikipedia editors chose for the exact
article, and only when that file is hosted on Wikimedia Commons under a licence
that allows reuse. No model calls are used here.
"""

from __future__ import annotations

import hashlib
import html
import http.client
import io
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.modules.content.grounding import contains_phrase, fold, mentions_loosely
from app.modules.content.media import license_allowed, sniff_image_type
from app.modules.content.sources import USER_AGENT, get_json, wiki_api

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
ALLOWED_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
MAX_DOWNLOAD = 12 * 1024 * 1024
MIN_SIDE = 170
HERO = (960, 540)
COMPACT = (960, 400)
TILE = (600, 600)
INK = (26, 15, 46)

_UNSUITABLE = re.compile(
    r"(?i)\b(nude|nudity|naked|erotic\w*|topless|corpse|dead bod\w+|autopsy|massacre|lynching|gore|cadaver|dissection|"
    r"genital\w*|pornograph\w*|sexual|violence|riots?|mugshot|caricature|screenshot|placeholder|no image|"
    r"locator maps?|location maps?|maps? of|diagrams?|flow ?charts?|coat of arms|signatures? of|autographs?|"
    r"wordmark|qr code|execution of|funeral of|decapitat\w*|behead\w*)\b"
)
_UNSUITABLE_NAME = re.compile(r"(?i)(^|\b)(logo|signature|autograph|map|chart|diagram|icon|flag of)\b")
_PERSON = re.compile(
    r"(?i)\b(born|actor|actress|singer|rapper|cricketer|footballer|player|director|composer|musician|presenter|"
    r"comedian|host|scientist|physicist|mathematician|writer|poet|emperor|king|queen|ruler|engineer|industrialist|"
    r"athlete|wrestler|boxer|chess|manager|coach|dancer|painter|astronomer|chemist|biologist|inventor|producer|"
    r"entertainer|lyricist|anchor|chef|businessman|\d{4}\s*[–-]\s*\d{4})"
)
_GROUP = re.compile(r"(?i)\b(band|group|duo|trio|quartet|ensemble)\b")


def strip_html(value: str) -> str:
    text = re.sub(r"(?s)<[^>]+>", " ", value or "")
    return " ".join(html.unescape(html.unescape(text)).split())


def clean_credit(value: str) -> str:
    """Shorten Commons author fields to a readable attribution."""
    text = re.sub(r"(?i)\b(unknown author|anonymous)\b(\s*\1\b)+", r"\1", value or "")
    text = re.sub(r"(?i)\banonymous unknown author\b", "Anonymous", text)
    text = re.sub(r"(?i)^(?:the )?original uploader was (.+?) at [\w ]+wikipedia.*$", r"\1", text)
    # Wiki signatures leave "( talk ) 23:45, 26 November 2010 (UTC)" behind the name.
    text = re.sub(r"(?i)\s*\(\s*(?:talk|contribs|contributions)(?:\s*[|·•,]\s*(?:talk|contribs|contributions))?\s*\)", "", text)
    text = re.sub(r"\s*\d{1,2}:\d{2},? \d{1,2} [A-Z][a-z]+ \d{4} \(UTC\)", "", text)
    text = re.sub(r"\s+([.,])", r"\1", text)
    text = re.sub(r"(?i)^(?:original|file)?:?\s*[^:]*\.(?:jpe?g|png|tiff?|webp)\s*:\s*", "", text)
    text = re.sub(r"(?i)https?://(?:www\.)?([^/\s]+)\S*", r"\1", text).strip(" :;,")
    # Link lists such as "Image: host Gallery: host archive copy at the Wayback Machine".
    text = re.sub(r"(?i)[\s,;(\[-]*\barchive[d]? copy at the wayback machine\b.*$", "", text)
    text = re.sub(r"(?i)^(?:image|source|gallery|link)\s*:\s*([\w.-]+\.[a-z]{2,})(?:\s+(?:image|source|gallery|link)\s*:.*)?$", r"\1", text)
    text = text.strip(" :;,")
    if len(text) > 80:
        text = text[:77].rstrip() + "..."
    return text or "Wikimedia Commons"


def base_title(title: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*$", "", title or "").strip()


def valid_image_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url or "")
    except ValueError:
        return False
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in ALLOWED_HOSTS and not parsed.username


def clean_url(url: str) -> str:
    return (url or "").split("?", 1)[0]


# ------------------------------------------------------------------ lookup


def lookup_pages(titles: list[str], *, timeout: float = 12.0) -> dict[str, dict[str, Any]]:
    """Resolve titles to article metadata, keyed by the requested title."""
    out: dict[str, dict[str, Any]] = {}
    unique = list(dict.fromkeys(t for t in titles if t))
    for start in range(0, len(unique), 40):
        chunk = unique[start:start + 40]
        payload = get_json(wiki_api(), {
            "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
            "prop": "pageimages|pageprops|description|langlinks", "piprop": "name|original", "pilicense": "free",
            "pilimit": 50, "lllang": "hi", "lllimit": "max", "titles": "|".join(chunk),
        }, timeout=timeout)
        query = (payload or {}).get("query") or {}
        alias: dict[str, str] = {}
        for row in [*(query.get("normalized") or []), *(query.get("redirects") or [])]:
            alias[row["from"]] = row["to"]
        pages = {page.get("title"): page for page in query.get("pages") or []}
        for title in chunk:
            resolved = title
            for _ in range(3):
                resolved = alias.get(resolved, resolved)
            page = pages.get(resolved)
            if not page or page.get("missing") or page.get("invalid"):
                continue
            props = page.get("pageprops") or {}
            if "disambiguation" in props:
                continue
            links = page.get("langlinks") or []
            original = page.get("original") or {}
            out[title] = {
                "title": page["title"],
                "requested": title,
                "wikidata": props.get("wikibase_item") or "",
                "description": page.get("description") or props.get("wikibase-shortdesc") or "",
                "file": (page.get("pageimage") or "").replace("_", " "),
                "width": original.get("width") or 0,
                "height": original.get("height") or 0,
                "hindi": base_title(links[0]["title"]) if links else "",
            }
    return out


def commons_info(files: list[str], *, timeout: float = 12.0) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    unique = list(dict.fromkeys(f for f in files if f))
    for start in range(0, len(unique), 25):
        chunk = unique[start:start + 25]
        payload = get_json(COMMONS_API, {
            "action": "query", "format": "json", "formatversion": 2, "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 960,
            "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Credit|Restrictions|Categories|ImageDescription|NonFree|AttributionRequired",
            "titles": "|".join("File:" + f for f in chunk),
        }, timeout=timeout)
        query = (payload or {}).get("query") or {}
        alias = {row["to"]: row["from"] for row in query.get("normalized") or []}
        for page in query.get("pages") or []:
            info = (page.get("imageinfo") or [None])[0]
            if not info:
                continue
            meta = {k: str((v or {}).get("value") or "") for k, v in (info.get("extmetadata") or {}).items()}
            name = alias.get(page["title"], page["title"]).split(":", 1)[1]
            out[name] = {
                "file": name,
                "url": clean_url(info.get("thumburl") or info.get("url") or ""),
                "page": info.get("descriptionurl") or "",
                "width": int(info.get("width") or 0),
                "height": int(info.get("height") or 0),
                "mime": info.get("mime") or "",
                "license": strip_html(meta.get("LicenseShortName", "")),
                "licenseUrl": meta.get("LicenseUrl", "").replace("http://", "https://"),
                "credit": strip_html(meta.get("Artist", "")) or strip_html(meta.get("Credit", "")),
                "restrictions": meta.get("Restrictions", ""),
                "categories": meta.get("Categories", ""),
                "description": strip_html(meta.get("ImageDescription", ""))[:400],
                "nonFree": meta.get("NonFree", "").lower() == "true",
            }
    return out


def image_issue(info: dict[str, Any] | None) -> str | None:
    """Why a Commons file cannot be used, or None."""
    if not info:
        return "not-on-commons"
    if info.get("nonFree") or not license_allowed(info.get("license")):
        return "license-not-allowed"
    if info["license"].lower().startswith("cc") and "by" in info["license"].lower() and not info.get("credit"):
        return "missing-attribution"
    categories = info.get("categories") or ""
    if re.search(r"(?i)copyright violations|deletion requests|media missing permission|no (source|permission|license) since", categories):
        return "license-under-review"
    if info["license"].lower().startswith("cc") and re.fullmatch(r"(?i)(unknown( author)?|anonymous|)", clean_credit(info.get("credit") or "")
                                                              if info.get("credit") else ""):
        # Only a known rights holder can waive or license a work.
        return "license-without-rights-holder"
    if "trademark" in (info.get("restrictions") or "").lower() or "communist" in (info.get("restrictions") or "").lower():
        return "restricted-use"
    if info.get("mime") not in {"image/jpeg", "image/png", "image/webp"}:
        return "unsupported-format"
    if min(info.get("width", 0), info.get("height", 0)) < MIN_SIDE:
        return "image-too-small"
    ratio = info["width"] / max(1, info["height"])
    if ratio > 3.2 or ratio < 0.4:
        return "extreme-aspect-ratio"
    if not valid_image_url(info.get("url", "")):
        return "invalid-url"
    name = re.sub(r"[_\-.]", " ", info.get("file", ""))
    if _UNSUITABLE.search(name) or _UNSUITABLE.search(info.get("categories", "")) or (
        _UNSUITABLE_NAME.search(name) and not re.search(r"(?i)chart (music )?awards|emtv logo", name)
    ):
        return "unsuitable-image"
    return None


def subject_kind(description: str) -> str:
    if _GROUP.search(description or ""):
        return "group"
    return "person" if _PERSON.search(description or "") else "thing"


def shared_portrait(info: dict[str, Any] | None, title: str, description: str) -> bool:
    """An uncropped photo naming the person beside someone else may be dominated by the other face."""
    if not info or subject_kind(description) != "person":
        return False
    name = re.sub(r"[_]", " ", info.get("file", ""))
    if re.search(r"(?i)crop", name):
        return False
    who = re.escape(base_title(title))
    other = r"[A-Z][a-z]+ [A-Z][a-z]+"
    joint = r"(?:,\s*|\s+(?:and|&|with|alongside|along with)\s+)"
    pattern = rf"(?i:{who})(?i:{joint})({other})|({other})(?i:{joint})(?i:{who})"
    found = re.search(pattern, name)
    if not found:
        name = (info.get("description") or "")[:80]
        found = re.match(pattern, name)
    if not found:
        return False
    around = name[found.start(1 if found.group(1) else 2):][:40]
    return not re.search(r"(?i)\b(trophy|award|cup|medal|prime|chief|new|world|film|the)\b", around)


# ------------------------------------------------------------------ matching


def name_forms(title: str, kind: str = "thing") -> list[str]:
    """Ways a question may name the subject."""
    base = base_title(title)
    forms = [base]
    trimmed = re.sub(r"(?i)^(the|mount|lake)\s+|\s+(river|f\.?c\.?|cf|a\.?f\.?c\.?|national park|stadium)$", "", base).strip()
    if trimmed and trimmed != base and len(trimmed) > 3:
        forms.append(trimmed)
    country = re.match(r"(.+?) (?:men's |women's )?national (?:cricket|football|soccer) team$", base)
    if country:
        forms.append(country.group(1))
    if "," in base:
        forms.append(base.split(",")[0])
    for sep in (":", " – ", " - ", " in Hinduism"):
        head = base.split(sep)[0].strip()
        if head != base and len(head) > 3:
            forms.append(head)
    words = base.split()
    if kind == "person" and len(words) >= 2 and len(words[-1]) >= 5:
        forms.append(words[-1])
    return forms


def names_subject(text: str, title: str, kind: str = "thing") -> bool:
    forms = name_forms(title, kind)
    if any(contains_phrase(text, form) for form in forms):
        return True
    plain = re.sub(r"(?<=\w)['’]s\b", "", text or "")  # "Vayu's son" names Vayu.
    if plain != text and any(contains_phrase(plain, form) for form in forms):
        return True
    # Spelling variants of the full name only ('Shakuntala' / 'Sakuntala').
    return len(fold(forms[0])) >= 6 and mentions_loosely(text, forms[0])


def reveals_answer(title: str, answer: str, kind: str = "thing") -> bool:
    """True when picturing `title` would give away `answer`."""
    if not answer:
        return False
    base = base_title(title)
    if names_subject(answer, title, kind) or contains_phrase(base, answer):
        return True
    shared = {w for w in fold(base).split() if len(w) >= 4} & {w for w in fold(answer).split() if len(w) >= 4}
    return bool(shared - {"india", "indian", "world", "film", "team", "national", "khan", "kumar", "singh", "sharma",
                     "great", "rail", "railway", "bridge", "temple", "fort", "palace", "park", "stadium", "cricket",
                     "football", "club", "city", "river", "lake", "mount", "mountain", "group", "royal", "super",
                     "united", "final", "series", "show", "house", "gate", "valley", "falls", "island", "north",
                     "south", "east", "west", "sweet", "rice", "curry"})


# ------------------------------------------------------------------ processing


def download(url: str, *, timeout: float = 20.0, attempts: int = 3) -> bytes:
    if not valid_image_url(url):
        raise ValueError("invalid-url")
    last = "download-failed"
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - allowlisted host
                if not valid_image_url(response.geturl()):
                    raise ValueError("invalid-redirect")
                data = response.read(MAX_DOWNLOAD + 1)
                expected = str((getattr(response, "headers", None) or {}).get("Content-Length") or "")
            if len(data) > MAX_DOWNLOAD:
                raise ValueError("image-too-large")
            if expected.isdigit() and len(data) < int(expected):
                # A sized read returns quietly when the connection drops part-way.
                raise http.client.IncompleteRead(data)
            return data
        except urllib.error.HTTPError as exc:
            last = f"http-{exc.code}"
            if exc.code not in {429, 500, 502, 503, 504}:
                break
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
            last = "download-timeout"
        if attempt + 1 < attempts:
            time.sleep(1.0 * (attempt + 1))
    raise ValueError(last)


def open_image(data: bytes):
    from PIL import Image, ImageOps, ImageStat

    if not sniff_image_type(data):
        raise ValueError("not-an-image")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        image = ImageOps.exif_transpose(image)
    except Exception as exc:  # noqa: BLE001 - any decoder failure is a broken image
        raise ValueError("corrupt-image") from exc
    if min(image.size) < MIN_SIDE * 0.75:
        raise ValueError("image-too-small")
    if image.mode in {"RGBA", "LA", "P"}:
        rgba = image.convert("RGBA")
        backdrop = Image.new("RGBA", rgba.size, (*INK, 255))
        image = Image.alpha_composite(backdrop, rgba)
    image = image.convert("RGB")
    if max(ImageStat.Stat(image.resize((64, 64))).stddev) < 6:
        raise ValueError("blank-image")
    return image


def perceptual_hash(image) -> str:
    small = image.convert("L").resize((9, 8))
    px = list(small.tobytes())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


def hash_distance(a: str, b: str) -> int:
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except (TypeError, ValueError):
        return 64


def _cover(image, size: tuple[int, int], focus_y: float = 0.5):
    from PIL import Image

    width, height = image.size
    target = size[0] / size[1]
    if width / height > target:
        crop_w = round(height * target)
        left = (width - crop_w) // 2
        box = (left, 0, left + crop_w, height)
    else:
        crop_h = round(width / target)
        top = round((height - crop_h) * focus_y)
        box = (0, top, width, top + crop_h)
    return image.crop(box).resize(size, Image.LANCZOS)


def _framed_front(image, size: tuple[int, int], kind: str):
    """The part of an image shown whole inside `size`, or None when the image fills the frame."""
    ratio, target = image.width / image.height, size[0] / size[1]
    if kind == "person" and ratio < 0.8 and 0.9 <= target <= 1.2:
        return None
    threshold = 0.78 if kind in {"person", "group"} else 0.62
    if min(ratio, target) / max(ratio, target) >= threshold:
        return None
    if kind == "person" and ratio < 0.9 and target > 1.2:
        # Keep head and shoulders so the face stays readable in a wide frame.
        return image.crop((0, 0, image.width, min(image.height, round(image.width * 1.05))))
    return image


def content_width(image, size: tuple[int, int], kind: str) -> float:
    """Share of the frame's width the sharp, centred photo fills. The app may trim the backdrop beside it."""
    front = _framed_front(image, size, kind)
    if front is None:
        return 1.0
    return min(1.0, round(front.width / front.height / (size[0] / size[1]) + 0.005, 2))


def frame_image(image, size: tuple[int, int], kind: str):
    """Fit an image to a fixed frame without cutting off faces.

    Returns (framed, fit). Images close to the frame shape are cropped. Others are
    shown whole over a blurred extension of the same picture.
    """
    from PIL import Image, ImageEnhance, ImageFilter

    ratio, target = image.width / image.height, size[0] / size[1]
    focus = 0.2 if kind in {"person", "group"} else 0.45
    if kind == "person" and ratio < 0.8 and 0.9 <= target <= 1.2:
        # A tall portrait in a square tile: keep head and shoulders so the face stays readable.
        return _cover(image, size, 0.1), "cover"
    front = _framed_front(image, size, kind)
    if front is None:
        return _cover(image, size, focus), "cover"
    back = _cover(image, (size[0] // 8, size[1] // 8), focus).filter(ImageFilter.GaussianBlur(4))
    back = ImageEnhance.Brightness(back.resize(size, Image.BILINEAR)).enhance(0.45)
    back = Image.blend(back, Image.new("RGB", size, INK), 0.35)
    scale = min(size[0] / front.width, size[1] / front.height)
    front = front.resize((max(1, round(front.width * scale)), max(1, round(front.height * scale))), Image.LANCZOS)
    back.paste(front, ((size[0] - front.width) // 2, (size[1] - front.height) // 2))
    return back, "framed"


def encode_jpeg(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=82, optimize=True, progressive=True)
    return buffer.getvalue()


def design_puzzle_image(tokens: list[str], size: tuple[int, int] = COMPACT) -> bytes:
    """Draw the given terms of a puzzle as tiles. The answer is never drawn."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", size, INK)
    draw = ImageDraw.Draw(image)
    tokens = [str(t) for t in tokens][:8] + ["?"]
    gap = 16
    cell = min(150, (size[0] - 60 - gap * (len(tokens) - 1)) // len(tokens))
    total = cell * len(tokens) + gap * (len(tokens) - 1)
    x = (size[0] - total) // 2
    y = (size[1] - cell) // 2
    for token in tokens:
        last = token == "?"
        draw.rounded_rectangle((x, y, x + cell, y + cell), radius=cell // 6,
                               fill=(198, 255, 61) if last else (44, 29, 77), outline=(255, 77, 141), width=3)
        font = ImageFont.load_default(size=max(14, int(cell * (0.5 if len(token) < 3 else 0.34))))
        draw.text((x + cell / 2, y + cell / 2), token, font=font, anchor="mm", fill=INK if last else (255, 255, 255))
        x += cell + gap
    return encode_jpeg(image)


# ------------------------------------------------------------------ registry


@dataclass
class PreparedImage:
    key: str
    data: bytes | None
    meta: dict[str, Any]


@dataclass
class ImageRegistry:
    """Tracks which images are in use so unrelated cards never share one."""

    used: list[dict[str, Any]] = field(default_factory=list)
    limit: int = 80
    timeout: float = 20.0
    prepared: int = 0
    _raw: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def in_use(self, subject_id: str, language: str) -> bool:
        return any(row.get("subjectId") == subject_id and row.get("language") == language for row in self.used)

    def conflict(self, *, subject_id: str, language: str, sha: str, phash: str) -> str | None:
        for row in self.used:
            same = row.get("sha256") == sha or (row.get("phash") and hash_distance(row["phash"], phash) <= 4)
            if row.get("subjectId") == subject_id:
                if row.get("language") == language:
                    return "subject-image-already-used"
                continue
            if same:
                return "duplicate-image"
        return None

    def prepare(self, page: dict[str, Any], info: dict[str, Any], *, language: str, category: str,
                size: tuple[int, int], alt: str, relation: str = "") -> PreparedImage:
        issue = image_issue(info)
        if issue:
            raise ValueError(issue)
        subject_id = page.get("wikidata") or hashlib.sha1(page["title"].encode()).hexdigest()[:12]
        if self.in_use(subject_id, language):
            raise ValueError("subject-image-already-used")
        with self._lock:
            if self.prepared >= self.limit:
                raise ValueError("image-limit")
            self.prepared += 1
        raw = self._raw.get(info["url"])
        if raw is None:
            raw = download(info["url"], timeout=self.timeout)
            try:
                image = open_image(raw)
            except ValueError as exc:
                if str(exc) != "corrupt-image":
                    raise
                raw = download(info["url"], timeout=self.timeout, attempts=1)
                image = open_image(raw)
            self._raw[info["url"]] = raw
        else:
            image = open_image(raw)
        phash = perceptual_hash(image)
        kind = subject_kind(page.get("description", ""))
        framed, _ = frame_image(image, size, kind)
        data = encode_jpeg(framed)
        sha = hashlib.sha256(data).hexdigest()
        key = f"feed/{category}/{re.sub(r'[^A-Za-z0-9]', '', subject_id)}-{sha[:16]}.jpg"
        with self._lock:
            problem = self.conflict(subject_id=subject_id, language=language, sha=sha, phash=phash)
            if problem:
                raise ValueError(problem)
            self.used.append({"subjectId": subject_id, "language": language, "sha256": sha, "phash": phash, "key": key})
        credit = clean_credit(info.get("credit") or "")
        meta = {
            "key": key, "subject": base_title(page["title"]), "subjectId": subject_id, "alt": alt or base_title(page["title"]),
            "credit": credit, "license": info["license"], "sourceUrl": info.get("page"), "provider": "wikimedia-commons",
            "match": "related-subject" if relation else "exact-subject", "sha256": sha, "phash": phash,
            "checkedAt": datetime.now(UTC).isoformat(timespec="seconds"), "width": size[0], "height": size[1],
            "fit": "cover", "focusY": 0.5, "contentWidth": content_width(image, size, kind),
        }
        if info.get("licenseUrl", "").startswith("https://"):
            meta["licenseUrl"] = info["licenseUrl"]
        if relation:
            meta["relation"] = relation[:80]
        return PreparedImage(key, data, meta)

    def release(self, key: str, language: str) -> None:
        with self._lock:
            self.used = [row for row in self.used if not (row.get("key") == key and row.get("language") == language)]


def image_counters() -> Counter[str]:
    return Counter({name: 0 for name in ("eligible", "attempted", "attached", "fallback", "failed", "notEligible", "required")})

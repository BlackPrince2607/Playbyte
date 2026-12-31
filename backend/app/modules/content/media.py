"""Image metadata, key validation and coverage rules for feed cards.

Metadata is stored under `quality_details.media`. Each entry names the storage
key it describes, so metadata for a replaced image is never served.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Any

_KEY_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9/_\-.]{0,512}$")
_IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")

# Categories whose cards are about concrete subjects that can be pictured.
IMAGE_ELIGIBLE_CATEGORIES = frozenset({
    "bollywood", "mythology", "tv-serials", "cricket", "football", "indian-foods", "general-knowledge", "kpop",
})
# Content types that cannot be played without their image.
IMAGE_REQUIRED_TYPES = frozenset({"image_guess", "image_question", "find_the_difference"})
IMAGE_REQUIRED_FORMATS = frozenset({"find_the_difference"})

ALLOWED_LICENSE = re.compile(
    r"(?i)^(cc0|cc[ -]zero|public domain|pd\b|pd-|no restrictions|cc[ -]by(?:[ -]sa)?(?:[ -]\d(?:\.\d)?)?(?:[ -][a-z\-]+)?$|"
    r"godl-india|ogl|fal$|free art licen[sc]e|attribution$|copyrighted free use|generated-by-maja)"
)
_BLOCKED_LICENSE = re.compile(r"(?i)(\bnc\b|\bnd\b|non-?commercial|no-?deriv|fair use|non-free|all rights reserved)")

_TEXT_FIELDS = {
    "subject": 160, "subjectId": 40, "alt": 200, "credit": 200, "license": 60, "licenseUrl": 300,
    "sourceUrl": 500, "provider": 40, "match": 40, "sha256": 64, "phash": 32, "checkedAt": 40, "fit": 10,
    "relation": 80,
}
_PUBLIC_FIELDS = ("subject", "alt", "credit", "license", "licenseUrl", "sourceUrl", "provider", "width", "height",
                  "aspectRatio", "fit", "focusY", "contentWidth")


def valid_media_key(key: Any) -> bool:
    return isinstance(key, str) and bool(_KEY_RE.match(key)) and ".." not in key and "//" not in key


def normalize_media_key(key: str | None) -> str | None:
    """Accept a storage key, or a full URL of an object in the moment-media bucket."""
    if key is None:
        return None
    value = str(key).strip()
    if not value:
        return None
    if "://" in value:
        match = re.search(r"/storage/v1/object/(?:public|sign)/moment-media/([^?#]+)", value)
        if not match:
            raise ValueError("Image keys must refer to an uploaded moment-media object.")
        value = match.group(1)
    value = value.lstrip("/")
    if not valid_media_key(value):
        raise ValueError("Invalid image key.")
    return value


def sniff_image_type(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def license_allowed(name: str | None) -> bool:
    value = (name or "").strip()
    return bool(value) and not _BLOCKED_LICENSE.search(value) and bool(ALLOWED_LICENSE.match(value))


def image_requirement(category: str | None, content_format: str | None = None, content_type: str | None = None) -> str:
    if (content_type or "") in IMAGE_REQUIRED_TYPES or (content_format or "") in IMAGE_REQUIRED_FORMATS:
        return "required"
    return "optional" if (category or "") in IMAGE_ELIGIBLE_CATEGORIES else "none"


def clean_image_meta(raw: Any, key: str | None) -> dict[str, Any] | None:
    """Validate one metadata entry. Returns None when it cannot be trusted."""
    if not isinstance(raw, dict) or not valid_media_key(key) or not str(key).lower().endswith(_IMAGE_EXT):
        return None
    if raw.get("key") not in (None, key):
        return None
    meta: dict[str, Any] = {"key": key}
    for name, limit in _TEXT_FIELDS.items():
        value = raw.get(name)
        if isinstance(value, str) and value.strip():
            meta[name] = " ".join(value.split())[:limit]
    for name in ("licenseUrl", "sourceUrl"):
        if name in meta and not meta[name].startswith("https://"):
            meta.pop(name)
    if not license_allowed(meta.get("license")) or not meta.get("subject"):
        return None
    if meta["license"].lower().startswith("cc") and "by" in meta["license"].lower() and not meta.get("credit"):
        return None
    width, height = raw.get("width"), raw.get("height")
    if type(width) is not int or type(height) is not int or not (64 <= width <= 4096 and 64 <= height <= 4096):
        return None
    meta["width"], meta["height"] = width, height
    meta["aspectRatio"] = round(width / height, 3)
    if meta.get("fit") not in {"cover", "contain"}:
        meta["fit"] = "cover"
    focus = raw.get("focusY")
    if isinstance(focus, (int, float)) and not isinstance(focus, bool) and 0 <= focus <= 1:
        meta["focusY"] = round(float(focus), 2)
    # Share of the width filled by the centred photo. The rest is blurred backdrop the app may trim.
    share = raw.get("contentWidth")
    if isinstance(share, (int, float)) and not isinstance(share, bool) and 0 < share <= 1:
        meta["contentWidth"] = round(float(share), 2)
    return meta


def build_media_record(body: Any, category: str | None) -> tuple[dict[str, Any] | None, list[str]]:
    """Build the stored media record. Returns (record, problems)."""
    raw = getattr(body, "imageMeta", None)
    requirement = image_requirement(category, getattr(body, "contentFormat", None), getattr(body, "contentType", None))
    if not isinstance(raw, dict):
        return None, []
    problems: list[str] = []
    record: dict[str, Any] = {
        "requirement": requirement,
        "eligible": bool(raw.get("eligible", requirement != "none")),
        "status": "missing",
    }
    key = getattr(body, "promptImageKey", None)
    if key:
        meta = clean_image_meta(raw.get("prompt"), key)
        if meta:
            record["prompt"] = meta
        else:
            problems.append("invalid-prompt-image-metadata")
    options: dict[str, Any] = {}
    supplied = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    for index, option in enumerate(body.option_payload()):
        option_key = option.get("imageKey") if isinstance(option, dict) else None
        if not option_key:
            continue
        meta = clean_image_meta(supplied.get(str(index)), option_key)
        if meta:
            options[str(option.get("sortOrder", index))] = meta
        else:
            problems.append(f"invalid-option-image-metadata:{index}")
    if options:
        record["options"] = options
    if record.get("prompt") or options:
        record["status"] = "attached"
    elif not record["eligible"]:
        record["status"] = "not-eligible"
    else:
        record["status"] = "fallback"
        record["reason"] = str(raw.get("reason") or (problems[0] if problems else "no-image"))[:120]
    return record, problems


def stored_media(details: Any) -> dict[str, Any]:
    media = details.get("media") if isinstance(details, dict) else None
    return media if isinstance(media, dict) else {}


def _public(meta: Any, key: str | None) -> dict[str, Any] | None:
    if not key or not isinstance(meta, dict) or meta.get("key") != key:
        return None
    return {name: meta[name] for name in _PUBLIC_FIELDS if meta.get(name) is not None}


def public_prompt_meta(details: Any, key: str | None) -> dict[str, Any] | None:
    return _public(stored_media(details).get("prompt"), key)


def public_option_meta(details: Any, sort_order: int, key: str | None) -> dict[str, Any] | None:
    options = stored_media(details).get("options")
    return _public(options.get(str(sort_order)), key) if isinstance(options, dict) else None


def media_entries(details: Any) -> list[dict[str, Any]]:
    media = stored_media(details)
    entries = [media["prompt"]] if isinstance(media.get("prompt"), dict) else []
    if isinstance(media.get("options"), dict):
        entries.extend(value for value in media["options"].values() if isinstance(value, dict))
    return entries


_NO_ATTRIBUTION = re.compile(r"(?i)^(cc0|cc[ -]zero|public domain|pd\b|pd-|no restrictions|copyrighted free use|generated-by-maja)")
# Sent by app builds that show an image's credit beside it.
CREDIT_HEADER = "X-Image-Credits"
client_shows_credits: ContextVar[bool] = ContextVar("client_shows_credits", default=False)


def needs_attribution(meta: dict[str, Any] | None) -> bool:
    return bool(meta) and not _NO_ATTRIBUTION.match(str(meta.get("license") or "").strip())


def withheld_from_client(meta: dict[str, Any] | None) -> bool:
    """Licensed images stay off builds that cannot display the credit their licence requires."""
    return needs_attribution(meta) and not client_shows_credits.get()

"""Topic lifecycle and category-specific expiration.

Policies are stored in content_category_policies. These defaults match migration 0019
and are used when a category has no stored policy.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

TOPIC_STATUSES = (
    "DISCOVERED",
    "VERIFIED",
    "ACTIVE",
    "EXPIRING",
    "EXPIRED",
    "INVALIDATED",
    "ARCHIVED",
)
INACTIVE_TOPIC_STATUSES = frozenset({"EXPIRED", "INVALIDATED", "ARCHIVED"})
CONTENT_CLASSES = frozenset({"trending", "current_event", "evergreen", "opinion", "educational"})

DEFAULT_POLICIES: dict[str, tuple[int | None, str, bool]] = {
    "cricket": (24, "event", False),
    "football": (24, "event", False),
    "bollywood": (72, "event", False),
    "tv-serials": (48, "event", False),
    "kpop": (48, "event", False),
    "indian-foods": (168, "time", True),
    "general-knowledge": (None, "evergreen", True),
    "boys-girls": (72, "time", True),
    "mythology": (None, "evergreen", True),
    "math-puzzles": (None, "inventory", True),
    "word-puzzles": (None, "inventory", True),
    "maths": (None, "inventory", True),
    "memory-games": (None, "inventory", True),
    "news": (12, "time", False),
}

_NON_ALNUM = re.compile(r"[^a-z0-9\u0900-\u097f]+")


@dataclass(frozen=True)
class CategoryPolicy:
    validity_hours: int | None
    expiry_mode: str
    evergreen_allowed: bool
    min_quality: float = 0.5


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def policy_for(category: str, stored: CategoryPolicy | None = None) -> CategoryPolicy:
    if stored is not None:
        return stored
    hours, mode, evergreen = DEFAULT_POLICIES.get(category, (36, "time", False))
    return CategoryPolicy(hours, mode, evergreen)


def topic_expiry(
    category: str,
    *,
    discovered_at: datetime,
    source_published_at: datetime | None = None,
    event_ends_at: datetime | None = None,
    policy: CategoryPolicy | None = None,
) -> datetime | None:
    """Expiry for a topic. Evergreen and inventory topics have no time expiry."""
    chosen = policy_for(category, policy)
    if chosen.expiry_mode in {"evergreen", "inventory"} or chosen.validity_hours is None:
        if event_ends_at is not None and chosen.expiry_mode == "event":
            return aware(event_ends_at)
        return None
    anchor = aware(source_published_at) or aware(discovered_at) or datetime.now(UTC)
    timed = anchor + timedelta(hours=chosen.validity_hours)
    event_end = aware(event_ends_at)
    if chosen.expiry_mode == "event" and event_end is not None and event_end < timed:
        return event_end
    return timed


def effective_expiry(card_expires_at: datetime | None, topic_expires_at: datetime | None) -> datetime | None:
    """A card cannot stay active beyond its topic."""
    card = aware(card_expires_at)
    topic = aware(topic_expires_at)
    if card is None:
        return topic
    if topic is None:
        return card
    return min(card, topic)


def topic_is_active(
    status: str,
    expires_at: datetime | None,
    *,
    now: datetime | None = None,
) -> bool:
    if status in INACTIVE_TOPIC_STATUSES:
        return False
    now = aware(now) or datetime.now(UTC)
    expiry = aware(expires_at)
    return expiry is None or expiry > now


def topic_status_at(
    status: str,
    expires_at: datetime | None,
    *,
    now: datetime | None = None,
    expiring_within: timedelta = timedelta(hours=6),
) -> str:
    if status in {"INVALIDATED", "ARCHIVED"}:
        return status
    now = aware(now) or datetime.now(UTC)
    expiry = aware(expires_at)
    if expiry is not None and expiry <= now:
        return "EXPIRED"
    if expiry is not None and expiry - now <= expiring_within and status in {"ACTIVE", "VERIFIED", "EXPIRING"}:
        return "EXPIRING"
    return status


def card_is_valid(
    *,
    card_status: str,
    card_ends_at: datetime | None,
    topic_status: str | None = None,
    topic_expires_at: datetime | None = None,
    now: datetime | None = None,
) -> bool:
    if card_status != "live":
        return False
    now = aware(now) or datetime.now(UTC)
    if topic_status is not None and not topic_is_active(topic_status, topic_expires_at, now=now):
        return False
    expiry = effective_expiry(card_ends_at, topic_expires_at)
    return expiry is None or expiry > now


def topic_can_produce_cards(status: str, expires_at: datetime | None, *, now: datetime | None = None) -> bool:
    return topic_is_active(status, expires_at, now=now)


def invalidate_topic() -> str:
    return "INVALIDATED"


def reverify_expiry(
    category: str,
    *,
    now: datetime,
    source_still_supports: bool,
    current_expires_at: datetime | None,
    status: str,
    event_ends_at: datetime | None = None,
    policy: CategoryPolicy | None = None,
) -> tuple[str, datetime | None]:
    """Extend validity only when the source still supports the topic and it was not invalidated."""
    if status in {"INVALIDATED", "ARCHIVED"} or not source_still_supports:
        return status, current_expires_at
    extended = topic_expiry(
        category,
        discovered_at=now,
        source_published_at=now,
        event_ends_at=event_ends_at,
        policy=policy,
    )
    return ("EXPIRED" if extended is not None and extended <= (aware(now) or datetime.now(UTC)) else "ACTIVE"), extended


def normalize_text(text: str) -> str:
    return _NON_ALNUM.sub(" ", (text or "").lower()).strip()


def normalized_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()[:24]


def topic_key(category: str, name: str) -> str:
    return f"{category}:{normalized_hash(name)}"


def concept_id(concept_key: str | None, prompt: str, *, answer: str | None = None) -> str:
    """Canonical concept shared by English and Hindi when both carry the same concept key."""
    key = (concept_key or "").strip()
    if key:
        return f"concept:{normalized_hash(key)}"
    basis = normalize_text(prompt)
    if answer:
        basis = f"{basis}|{normalize_text(answer)}"
    return f"concept:{normalized_hash(basis)}"


def classify_content(
    *,
    category: str,
    has_live_trend: bool,
    source_type: str,
    is_knowledge: bool,
    policy: CategoryPolicy | None = None,
) -> str:
    if has_live_trend and source_type in {"rss", "brief"}:
        return "trending" if source_type == "rss" else "current_event"
    chosen = policy_for(category, policy)
    if is_knowledge and chosen.evergreen_allowed:
        return "educational" if category in {"general-knowledge", "mythology"} else "evergreen"
    if chosen.evergreen_allowed:
        return "evergreen"
    return "opinion"


def cap_card_expiry(card_ends_at: datetime | None, topic_expires_at: datetime | None) -> datetime | None:
    return effective_expiry(card_ends_at, topic_expires_at)

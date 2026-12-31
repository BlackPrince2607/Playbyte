"""Content lifecycle: per-user exposure, concept identity, and reuse eligibility.

Global validity decides whether content may be served to anyone. User exposure decides
whether a particular viewer should see it again. A new database row does not make a
concept new: identity follows the stored concept, the normalized prompt, and close
wording within the same category and language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from app.modules.content.lifecycle import (
    INACTIVE_TOPIC_STATUSES,
    effective_expiry,
    normalize_text,
    policy_for,
)

SUPPRESSING_VIEW_STATUSES = frozenset({"SEEN", "SKIPPED", "ANSWERED"})
EVERGREEN_CLASSES = frozenset({"evergreen", "educational"})
CURRENT_CLASSES = frozenset({"trending", "current_event"})
EVERGREEN_CATEGORIES = frozenset(
    {"general-knowledge", "mythology", "math-puzzles", "word-puzzles", "maths", "memory-games", "indian-foods"}
)

_TOKEN_RE = re.compile(r"[a-z0-9\u0900-\u097f_]+")
_SYNONYMS = {
    "theater": "theatre",
    "cinema": "theatre",
    "cinemas": "theatre",
    "theatres": "theatre",
    "theaters": "theatre",
    "movie": "film",
    "movies": "film",
    "films": "film",
    "ott": "stream",
    "streaming": "stream",
    "streamed": "stream",
    "favourite": "favorite",
}
_STOPWORDS = frozenset(
    {
        "the", "and", "you", "your", "would", "rather", "what", "which", "who", "how", "are",
        "is", "a", "an", "or", "to", "of", "in", "on", "at", "for", "with", "do", "does",
        "this", "that", "tonight", "today", "क्या", "आप", "है", "या", "की", "का", "के", "को",
    }
)
_GENERIC = re.compile(
    r"(?i)^\s*("
    r"who\s+is\s+your\s+favou?rite\b|"
    r"which\s+(?:\w+\s+){0,4}do\s+you\s+(?:prefer|like|love)\b|"
    r"what\s+is\s+your\s+favou?rite\b|"
    r"chai\s+or\s+coffee\s*\??\s*$|"
    r"(?:theatre|theater)\s+or\s+ott\s*\??\s*$"
    r")"
)


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def prompt_key(prompt: str | None, language: str | None) -> str:
    lang = "hi" if (language or "en").lower().startswith("hi") else "en"
    return f"prompt:{lang}:{normalize_text(prompt or '')}"


def concept_keys(
    *,
    prompt: str | None,
    language: str | None,
    concept_id: str | None = None,
    prompt_hi: str | None = None,
) -> set[str]:
    """Stable identities for one card. A shared concept id links English and Hindi."""
    keys = {prompt_key(prompt, language)}
    if concept_id:
        keys.add(f"concept:{concept_id}")
    if (prompt_hi or "").strip():
        keys.add(prompt_key(prompt_hi, "hi"))
    return keys


def game_concept_keys(*, item_id: str, item_type: str | None, concept_id: str | None, answer: str | None = None) -> set[str]:
    base = item_id[:-3] if item_id.endswith(".hi") else item_id
    keys = {f"game:{item_type or ''}:{base}"}
    if concept_id:
        keys.add(f"concept:{concept_id}")
    if (answer or "").strip():
        keys.add(f"game-answer:{item_type or ''}:{normalize_text(answer or '')}")
    return keys


@lru_cache(maxsize=200_000)
def semantic_tokens(text: str | None) -> frozenset[str]:
    found = set()
    for token in _TOKEN_RE.findall(normalize_text(text or "")):
        token = _SYNONYMS.get(token, token)
        if token in _STOPWORDS:
            continue
        found.add(token)
    return found


def wording_similarity(a: str | None, b: str | None) -> float:
    left, right = semantic_tokens(a), semantic_tokens(b)
    if not left or not right:
        return 0.0
    digits_left = {token for token in left if token.isdigit()}
    digits_right = {token for token in right if token.isdigit()}
    if digits_left != digits_right:
        return 0.0
    overlap = len(left & right)
    jaccard = overlap / len(left | right)
    smaller = min(len(left), len(right))
    containment = overlap / smaller if smaller >= 2 else 0.0
    return max(jaccard, containment if containment == 1.0 else 0.0)


def equivalent_wording(
    a: str | None,
    b: str | None,
    *,
    threshold: float = 0.6,
) -> bool:
    if normalize_text(a or "") and normalize_text(a or "") == normalize_text(b or ""):
        return True
    left, right = semantic_tokens(a), semantic_tokens(b)
    if min(len(left), len(right)) < 2:
        return False
    return wording_similarity(a, b) >= threshold


@dataclass
class ContentRecord:
    id: str
    kind: str
    prompt: str
    language: str
    category: str | None
    created_at: datetime | None
    status: str
    concept_id: str | None = None
    prompt_hi: str | None = None
    content_class: str | None = None
    topic_status: str | None = None
    topic_expires_at: datetime | None = None
    ends_at: datetime | None = None
    quality_score: float | None = None
    last_verified_at: datetime | None = None
    source_reference: str | None = None
    quality_outcome: str | None = None
    editorial_status: str | None = None
    tags: list[str] = field(default_factory=list)
    item_type: str | None = None

    def keys(self) -> set[str]:
        if self.kind == "item":
            return game_concept_keys(
                item_id=self.id,
                item_type=self.item_type,
                concept_id=self.concept_id,
                answer=self.prompt,
            )
        return concept_keys(
            prompt=self.prompt,
            language=self.language,
            concept_id=self.concept_id,
            prompt_hi=self.prompt_hi,
        )


def same_concept(a: ContentRecord, b: ContentRecord) -> bool:
    if a.id == b.id and a.kind == b.kind:
        return True
    if a.keys() & b.keys():
        return True
    if a.kind != b.kind:
        return False
    if a.kind == "item":
        return False
    if (a.language or "en") != (b.language or "en"):
        return False
    if a.category and b.category and a.category != b.category:
        return False
    return equivalent_wording(a.prompt, b.prompt)


def resolved_class(record: ContentRecord) -> str:
    if record.content_class:
        return record.content_class
    if "seasonal" in {tag.lower() for tag in record.tags}:
        return "seasonal"
    if record.kind == "item":
        return "evergreen"
    if record.category in EVERGREEN_CATEGORIES:
        return "evergreen"
    policy = policy_for(record.category or "")
    if policy.expiry_mode == "event":
        return "current_event"
    return "opinion"


@dataclass(frozen=True)
class ReuseDecision:
    eligible: bool
    reason: str | None
    validity: str
    content_class: str
    needs_verification: bool


def reuse_eligibility(record: ContentRecord, *, now: datetime | None = None) -> ReuseDecision:
    """Whether content may be reused for a user who has not seen its concept.

    Age alone never rejects content.
    """
    now = aware(now) or datetime.now(UTC)
    content_class = resolved_class(record)
    needs_verification = False

    def reject(reason: str, validity: str) -> ReuseDecision:
        return ReuseDecision(False, reason, validity, content_class, needs_verification)

    if record.kind == "moment":
        if record.status in {"retired"}:
            return reject("archived", "archived")
        if record.status in {"draft", "ready", "scheduled"}:
            return reject(f"not-published:{record.status}", record.status)
        if record.status == "closed":
            return reject("card-expired", "expired")
        if record.editorial_status == "invalidated":
            return reject("invalidated", "invalidated")
    else:
        if record.status in {"archived", "retired", "invalidated", "rejected"}:
            return reject(record.status, "archived" if record.status == "retired" else record.status)
        if record.status != "approved":
            return reject(f"not-approved:{record.status}", record.status)

    if record.topic_status in INACTIVE_TOPIC_STATUSES:
        status = (record.topic_status or "").lower()
        return reject(f"topic-{status}", "invalidated" if status == "invalidated" else "expired" if status == "expired" else "archived")
    expiry = effective_expiry(record.ends_at, record.topic_expires_at)
    if expiry is not None and expiry <= now:
        return reject("expired", "expired")

    if record.quality_outcome == "rejected":
        return reject("quality-rejected", "invalid")
    if record.quality_score is not None:
        score = float(record.quality_score)
        score = score / 100 if score > 1 else score
        if score < 0.5:
            return reject("low-quality", "invalid")
    if record.kind == "moment" and _GENERIC.search(record.prompt or ""):
        return reject("generic-prompt", "invalid")

    if content_class == "seasonal":
        if "in-season" not in {tag.lower() for tag in record.tags}:
            return reject("outside-season", "stale")
    if content_class in CURRENT_CLASSES:
        verified = aware(record.last_verified_at)
        active_topic = record.topic_status in {"ACTIVE", "VERIFIED", "EXPIRING"}
        # Cards without topic metadata keep the expiry already enforced by their own end time.
        # A linked topic that is no longer active was rejected above.
        if record.topic_status is not None and not active_topic:
            return reject("event-context-not-current", "stale")
        if not active_topic and verified is not None and now - verified > timedelta(hours=72):
            return reject("event-context-not-current", "stale")
        if record.topic_status is None and verified is None:
            needs_verification = True
    if content_class in EVERGREEN_CLASSES and record.kind == "moment":
        factual = (record.category or "") in {"general-knowledge", "mythology"}
        if factual and record.last_verified_at is None and record.quality_score is None:
            needs_verification = True

    validity = "valid"
    return ReuseDecision(True, None, validity, content_class, needs_verification)


class ConceptIndex:
    """Lookup for earlier records that share a concept, without comparing every pair."""

    def __init__(self, records: list[ContentRecord]) -> None:
        self.by_key: dict[str, list[ContentRecord]] = {}
        self.by_token: dict[tuple[str, str, str], list[ContentRecord]] = {}
        for record in records:
            for key in record.keys():
                self.by_key.setdefault(key, []).append(record)
            if record.kind != "moment":
                continue
            bucket = (record.language or "en", record.category or "")
            for token in semantic_tokens(record.prompt):
                self.by_token.setdefault((*bucket, token), []).append(record)

    def matches(self, record: ContentRecord) -> list[ContentRecord]:
        found: dict[tuple[str, str], ContentRecord] = {}
        for key in record.keys():
            for other in self.by_key.get(key, []):
                found[(other.kind, other.id)] = other
        if record.kind == "moment":
            bucket = (record.language or "en", record.category or "")
            tokens = semantic_tokens(record.prompt)
            overlap: dict[str, int] = {}
            candidates: dict[str, ContentRecord] = {}
            for token in tokens:
                for other in self.by_token.get((*bucket, token), []):
                    overlap[other.id] = overlap.get(other.id, 0) + 1
                    candidates[other.id] = other
            for other_id, shared in overlap.items():
                other = candidates[other_id]
                if shared < 2 and len(tokens) > 1:
                    continue
                if equivalent_wording(record.prompt, other.prompt):
                    found[(other.kind, other.id)] = other
        return list(found.values())

    def earlier(self, record: ContentRecord) -> ContentRecord | None:
        created = aware(record.created_at)
        earliest = None
        for other in self.matches(record):
            if other.id == record.id and other.kind == record.kind:
                continue
            other_created = aware(other.created_at)
            if other_created is None:
                continue
            if created is not None and other_created >= created:
                continue
            if earliest is None or other_created < aware(earliest.created_at):  # type: ignore[operator]
                earliest = other
        return earliest


def concept_first_seen(record: ContentRecord, history: list[ContentRecord]) -> tuple[datetime | None, ContentRecord | None]:
    earliest: ContentRecord | None = None
    for other in history:
        if other.id == record.id and other.kind == record.kind:
            continue
        if other.created_at is None:
            continue
        if record.created_at is not None and aware(other.created_at) >= aware(record.created_at):  # type: ignore[operator]
            continue
        if not same_concept(record, other):
            continue
        if earliest is None or aware(other.created_at) < aware(earliest.created_at):  # type: ignore[operator]
            earliest = other
    if earliest is None:
        return aware(record.created_at), None
    return aware(earliest.created_at), earliest


def novelty_tier(record: ContentRecord, *, reused: bool) -> int:
    """Lower is served first. New concepts lead; reused concepts and evergreen follow."""
    if not reused:
        return 0
    if resolved_class(record) in EVERGREEN_CLASSES:
        return 2
    return 1


def view_suppresses(status: str | None) -> bool:
    return (status or "SEEN") in SUPPRESSING_VIEW_STATUSES


def audit_recommendation(record: ContentRecord, *, earlier: ContentRecord | None, decision: ReuseDecision, copies: int) -> str:
    if not decision.eligible:
        if decision.reason in {"generic-prompt", "low-quality", "quality-rejected", "event-context-not-current", "expired", "topic-expired", "topic-invalidated"}:
            return "retire"
        return "manual-review"
    if earlier is not None and record.kind == "moment":
        return "manual-review"
    if copies > 1 and record.kind == "moment":
        return "manual-review"
    if decision.needs_verification or (record.kind == "moment" and record.topic_status is None and decision.content_class in CURRENT_CLASSES):
        return "manual-review"
    return "reusable"


def annotate_library(
    entries: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    only: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Attach lifecycle and reuse fields to CMS library entries.

    With ``only`` set to a (kind, id) pair, just that entry is annotated and the
    others serve as concept history.
    """
    now = aware(now) or datetime.now(UTC)
    records: list[ContentRecord] = []
    for entry in entries:
        if entry["kind"] == "item":
            records.append(
                ContentRecord(
                    id=str(entry["id"]),
                    kind="item",
                    prompt=str(entry.get("answer") or entry.get("prompt") or entry["id"]),
                    language=entry.get("language") or "en",
                    category=entry.get("category"),
                    created_at=_parse(entry.get("createdAt")),
                    status=str(entry.get("status") or ""),
                    concept_id=entry.get("conceptId"),
                    ends_at=_parse(entry.get("endsAt")),
                    tags=list(entry.get("tags") or []),
                    item_type=entry.get("type"),
                )
            )
        else:
            details = entry.get("qualityDetails") if isinstance(entry.get("qualityDetails"), dict) else {}
            records.append(
                ContentRecord(
                    id=str(entry["id"]),
                    kind="moment",
                    prompt=entry.get("prompt") or "",
                    language=entry.get("language") or "en",
                    category=entry.get("category"),
                    created_at=_parse(entry.get("createdAt")),
                    status=str(entry.get("status") or ""),
                    concept_id=entry.get("conceptId"),
                    prompt_hi=entry.get("promptHi"),
                    content_class=entry.get("contentClass"),
                    topic_status=entry.get("topicStatus"),
                    topic_expires_at=_parse(entry.get("topicExpiresAt")),
                    ends_at=_parse(entry.get("endsAt")),
                    quality_score=entry.get("qualityScore"),
                    last_verified_at=_parse(entry.get("lastVerifiedAt")),
                    source_reference=entry.get("sourceReference"),
                    quality_outcome=details.get("outcome"),
                    editorial_status=details.get("editorialStatus"),
                    tags=list(entry.get("tags") or []),
                )
            )
    index = ConceptIndex(records)
    for entry, record in zip(entries, records, strict=True):
        if only is not None and (record.kind, record.id) != only:
            continue
        matched = index.matches(record)
        matches = [other for other in matched if not (other.id == record.id and other.kind == record.kind)]
        created = aware(record.created_at)
        earlier = None
        for other in matches:
            other_created = aware(other.created_at)
            if other_created is None or (created is not None and other_created >= created):
                continue
            if earlier is None or other_created < aware(earlier.created_at):  # type: ignore[operator]
                earlier = other
        first_seen = aware(earlier.created_at) if earlier and earlier.created_at else aware(record.created_at)
        decision = reuse_eligibility(record, now=now)
        created = aware(record.created_at)
        age_days = (now - created).days if created else None
        engagement = entry.get("engagement") or {}
        viewers = int(engagement.get("viewers") or 0)
        skips = int(engagement.get("skips") or 0)
        skip_rate = skips / viewers if viewers else None
        copies = len(matches) + 1
        flags = []
        if earlier is None:
            flags.append("new-concept")
        else:
            flags.append("reused-concept")
        if decision.content_class in EVERGREEN_CLASSES:
            flags.append("evergreen")
        if decision.validity in {"stale"} or decision.reason == "event-context-not-current":
            flags.append("stale")
        if decision.validity == "expired" or entry.get("libraryStatus") == "expired":
            flags.append("expired")
        if decision.needs_verification:
            flags.append("needs-verification")
        same_language_copies = 1 + sum(1 for other in matches if other.language == record.language)
        if same_language_copies >= 3 or (record.kind == "moment" and copies >= 3):
            flags.append("high-repetition")
        if record.kind == "item" and earlier is not None and earlier.language != record.language and same_language_copies == 1:
            flags = [flag for flag in flags if flag != "reused-concept"]
            flags.append("language-equivalent")
        if skip_rate is not None and viewers >= 5 and skip_rate >= 0.5:
            flags.append("low-engagement")
        recommendation = audit_recommendation(record, earlier=earlier, decision=decision, copies=copies)
        entry["lifecycle"] = {
            "originalCreationDate": entry.get("createdAt"),
            "conceptFirstSeenAt": first_seen.isoformat() if first_seen else None,
            "lastVerifiedAt": entry.get("lastVerifiedAt"),
            "contentAgeDays": age_days,
            "contentClass": decision.content_class,
            "globalValidity": decision.validity if entry.get("libraryStatus") not in {"archived", "expired", "invalidated"} else entry.get("libraryStatus"),
            "reuseEligible": decision.eligible,
            "reuseRejectionReason": decision.reason,
            "concept": "reused" if earlier else "new",
            "conceptCopies": copies,
            "distinctUsersExposed": viewers,
            "usersSkipped": skips,
            "usersAnswered": int(engagement.get("answered") or 0) or int(engagement.get("responses") or 0),
            "flags": flags,
            "recommendation": recommendation,
            "earlierRecordId": earlier.id if earlier else None,
            "missingTopicMetadata": record.kind == "moment" and not entry.get("topicId"),
        }
    return entries


def _parse(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return aware(value)
    try:
        return aware(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def as_record_from_mapping(row: dict[str, Any], *, kind: str) -> ContentRecord:
    details = row.get("quality_details") if isinstance(row.get("quality_details"), dict) else {}
    if kind == "item":
        locale = row.get("locale") or "en"
        categories = list(row.get("categories") or [])
        attributes = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        prompt = next(
            (attributes[key] for key in ("prompt", "question", "text", "title") if isinstance(attributes.get(key), str)),
            None,
        )
        return ContentRecord(
            id=str(row["id"]),
            kind="item",
            prompt=str(prompt or row.get("answer") or row["id"]),
            language="hi" if str(locale).startswith("hi") else "en",
            category=categories[0] if categories else None,
            created_at=row.get("created_at"),
            status=str(row.get("status") or ""),
            concept_id=row.get("content_concept_id"),
            ends_at=row.get("expires_at"),
            tags=list(row.get("tags") or []),
            item_type=row.get("type"),
        )
    return ContentRecord(
        id=str(row["id"]),
        kind="moment",
        prompt=row.get("prompt") or "",
        language=row.get("content_lang") or "en",
        category=row.get("category_slug") or row.get("category"),
        created_at=row.get("created_at"),
        status=str(row.get("status") or ""),
        concept_id=row.get("content_concept_id"),
        prompt_hi=row.get("prompt_hi"),
        content_class=row.get("content_class"),
        topic_status=row.get("topic_status"),
        topic_expires_at=row.get("topic_expires_at"),
        ends_at=row.get("ends_at"),
        quality_score=row.get("quality_score"),
        last_verified_at=row.get("last_verified_at"),
        source_reference=row.get("source_reference"),
        quality_outcome=details.get("outcome"),
        editorial_status=details.get("editorialStatus"),
        tags=list(row.get("tags") or []),
    )

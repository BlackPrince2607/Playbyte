import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import Table, and_, case, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.postgres.models import (
    Category,
    ContentTag,
    ContentTopic,
    ContentWindow,
    CrowdSnapshot,
    Friendship,
    GuestInterest,
    MiniGame,
    Moment,
    MomentTag,
    MomentView,
    Profile,
    Response,
    ResponseVisibility,
    UserInterest,
)
from app.infrastructure.storage.objects import get_object_storage
from app.modules.content.freshness import (
    ConceptIndex,
    ContentRecord,
    novelty_tier,
    reuse_eligibility,
    same_concept,
    view_suppresses,
)
from app.modules.crowd.volume import volume_state
from app.modules.feed.availability import game_available, moment_available
from app.modules.feed.eligibility import (
    exhausted_game_keys,
    game_identity,
    game_last_interactions,
    select_eligible_games,
)
from app.modules.feed.exposure import actor_guest_ids, concept_history, exposed_moments
from app.modules.feed.game_interests import game_matches_interests
from app.modules.feed.ranking import (
    FeedCursor,
    RankedItem,
    diversify,
    fill_priority_page,
    rotate_games,
    weighted_score,
)
from app.modules.feed.word_puzzles import word_puzzle_allowed
from app.modules.runtime_config.difficulty import apply_runtime_game_config
from app.modules.social.service import EMPTY_ENGAGEMENT, engagement_for, game_engagement_for

# Random score added per request: reshuffles moments within the same tier (interest match is +100,
# freshness up to +50) while active-window moments (+1000) still lead.
MOMENT_JITTER = 100.0
# Unanswered cards always lead. Fresh unanswered (current batch) lead stale unanswered.
# Answered cards recycle only after every unattended card of that kind.
UNANSWERED_BOOST = 10_000.0
FRESH_HOURS = 24.0
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]+")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]+")
_MULTI_SPACE_RE = re.compile(r"\s{2,}")
_HAS_LATIN_RE = re.compile(r"[A-Za-z0-9]")
_LATIN_TOKEN_RE = re.compile(r"(?:^|\s)[A-Za-z][A-Za-z0-9''!?.%&-]{0,40}(?=\s|$)")
_QUOTED_RE = re.compile(r"[\"'‘’“”]([^\"'‘’“”]{1,48})[\"'‘’“”]")


def _latin_display(text: str | None) -> str:
    """English UI (EN agent prompt): Latin only — never fall back to Devanagari/Arabic raw."""
    if not text:
        return ""
    cleaned = _DEVANAGARI_RE.sub(" ", text)
    cleaned = _ARABIC_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s*[|/·]+\s*", " ", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip(" -")
    cleaned = re.sub(r"([?!])\s*[?!]+$", r"\1", cleaned).strip()
    if not cleaned or not _HAS_LATIN_RE.search(cleaned):
        return ""
    return cleaned


def _hindi_display(text: str | None) -> str:
    """Hindi UI (HI agent / localize prompts): Devanagari only — never fall back to Latin-only raw."""
    if not text:
        return ""
    raw = text.strip()
    cleaned = _ARABIC_RE.sub(" ", raw)
    if not _DEVANAGARI_RE.search(cleaned):
        return ""
    cleaned = re.sub(r"\s*[|/·]+\s*", " ", cleaned)
    quoted: list[str] = []

    def _hold_quote(match: re.Match[str]) -> str:
        quoted.append(match.group(0))
        return f" ⟦{len(quoted) - 1}⟧ "

    cleaned = _QUOTED_RE.sub(_hold_quote, cleaned)
    cleaned = _LATIN_TOKEN_RE.sub(" ", cleaned)
    for i, chunk in enumerate(quoted):
        cleaned = cleaned.replace(f"⟦{i}⟧", chunk)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    cleaned = re.sub(r"([?!])\s*[?!]+$", r"\1", cleaned).strip()
    if not cleaned or not _DEVANAGARI_RE.search(cleaned):
        return ""
    return cleaned


def media_url(key: str | None) -> str | None:
    if not key:
        return None
    from app.modules.content.media import normalize_media_key

    try:
        cleaned = normalize_media_key(key)
    except ValueError:
        # A malformed key would only produce a broken URL.
        return None
    return get_object_storage().public_url("moment-media", cleaned) if cleaned else None


async def interest_ids(session: AsyncSession, user_id: UUID | None, guest_id: UUID | None) -> set[UUID]:
    if user_id:
        rows = await session.scalars(select(UserInterest.category_id).where(UserInterest.user_id == user_id))
        return set(rows)
    if guest_id:
        rows = await session.scalars(
            select(GuestInterest.category_id).where(GuestInterest.guest_session_id == guest_id)
        )
        return set(rows)
    return set()


async def interest_slugs(session: AsyncSession, user_id: UUID | None, guest_id: UUID | None) -> set[str]:
    ids = await interest_ids(session, user_id, guest_id)
    if not ids:
        return set()
    rows = await session.scalars(select(Category.slug).where(Category.id.in_(ids)))
    return {slug for slug in rows if slug}


def _wants_hindi(lang: str | None) -> bool:
    return lang is not None and lang.lower().startswith("hi")


def _moment_is_fresh(m: Moment, now: datetime) -> bool:
    starts = m.starts_at
    if starts is None:
        return False
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=UTC)
    from app.modules.runtime_config.store import current_config

    fresh_hours = float(current_config()["feed"]["freshHours"] or FRESH_HOURS)
    return (now - starts).total_seconds() <= fresh_hours * 3600


def _moment_matches_lang(m: Moment, lang: str | None) -> bool:
    """Keep English and Hindi moment pools separate.

    - lang=hi → content_lang=hi, or legacy bilingual EN rows that still have prompt_hi
    - lang=en / missing → content_lang=en only (never Hindi-native cards)
    """
    content_lang = (getattr(m, "content_lang", None) or "en").strip().lower()
    if _wants_hindi(lang):
        if content_lang == "hi":
            return True
        # Legacy one-card bilingual until the next refresh retires them.
        return content_lang == "en" and bool((getattr(m, "prompt_hi", None) or "").strip())
    return content_lang != "hi"


async def load_live_moments(session: AsyncSession, *, lang: str | None = None) -> list[Moment]:
    now = datetime.now(UTC)
    stmt = (
        select(Moment)
        .outerjoin(ContentTopic, Moment.topic_id == ContentTopic.id)
        .options(selectinload(Moment.options), selectinload(Moment.category))
        .where(Moment.status == "live")
        .where(or_(Moment.starts_at.is_(None), Moment.starts_at <= now))
        .where(or_(Moment.ends_at.is_(None), Moment.ends_at > now))
        # Effective expiry is the earlier of the card and its topic. Invalidated topics stay out.
        .where(
            or_(
                Moment.topic_id.is_(None),
                and_(
                    ContentTopic.topic_status.notin_(("EXPIRED", "INVALIDATED", "ARCHIVED")),
                    or_(ContentTopic.expires_at.is_(None), ContentTopic.expires_at > now),
                ),
            )
        )
    )
    rows = list(await session.scalars(stmt))
    return [
        m for m in rows
        if _moment_matches_lang(m, lang)
        and _trivia_option_count_ok(m)
        and _has_localized_copy(m, lang)
        and _factual_answer_ok(m)
    ]


def _factual_answer_ok(m: Moment) -> bool:
    """Keep cards that failed verification, or still need review, out of feed delivery."""
    from app.modules.content.verification import moment_deliverable

    return moment_deliverable(
        m.prompt,
        list(getattr(m, "options", None) or []),
        scoring_mode=getattr(m, "scoring_mode", None),
        content_format=getattr(m, "content_format", None),
        quality_details=getattr(m, "quality_details", None),
    )


def _trivia_option_count_ok(m: Moment) -> bool:
    """Scored trivia and quiz cards are shown only when they have exactly four options."""
    if getattr(m, "scoring_mode", None) != "correct_option":
        return True
    options = getattr(m, "options", None) or []
    return len(options) == 4 and sum(bool(option.is_correct) for option in options) == 1


_NUMERIC_LABEL_RE = re.compile(r"^[\d\s.,:%+\-−×/=₹$€£()°]+$")


def _localized_copy(value: str | None, hindi_value: str | None, content_lang: str, lang: str | None) -> str:
    if content_lang == "hi":
        raw = (value or "").strip()
        # Years and scores read the same in Hindi.
        if raw and any(ch.isdigit() for ch in raw) and _NUMERIC_LABEL_RE.match(raw):
            return raw
        return _hindi_display(value)
    return _hindi_display(hindi_value) if _wants_hindi(lang) else _latin_display(value)


def _has_localized_copy(m: Moment, lang: str | None) -> bool:
    content_lang = (m.content_lang or "en").strip().lower()
    return bool(_localized_copy(m.prompt, m.prompt_hi, content_lang, lang)) and bool(m.options) and all(
        option.image_key or _localized_copy(option.label, option.label_hi, content_lang, lang) for option in m.options
    )


async def tags_for_moments(session: AsyncSession, moment_ids: list[UUID]) -> dict[UUID, list[dict]]:
    if not moment_ids:
        return {}
    rows = await session.execute(
        select(MomentTag.moment_id, ContentTag)
        .join(ContentTag, ContentTag.id == MomentTag.tag_id)
        .where(MomentTag.moment_id.in_(moment_ids))
    )
    out: dict[UUID, list[dict]] = {mid: [] for mid in moment_ids}
    for moment_id, tag in rows:
        out.setdefault(moment_id, []).append({"slug": tag.slug, "name": tag.name})
    return out


async def active_window_ids(session: AsyncSession, *, at: datetime | None = None) -> set[UUID]:
    now = at or datetime.now(UTC)
    rows = await session.scalars(
        select(ContentWindow.id).where(
            ContentWindow.status == "active",
            ContentWindow.starts_at <= now,
            ContentWindow.ends_at > now,
        )
    )
    return set(rows)


async def seen_moment_ids(
    session: AsyncSession, moment_ids: list[UUID], user_id: UUID | None, guest_id: UUID | None
) -> set[UUID]:
    if not moment_ids or not (user_id or guest_id):
        return set()
    owner = await _history_owner(session, MomentView, user_id, guest_id)
    if owner is None:
        return set()
    rows = await session.scalars(
        select(MomentView.moment_id).where(
            MomentView.moment_id.in_(moment_ids),
            owner,
            or_(MomentView.interaction_status.is_(None), MomentView.interaction_status != "FETCHED"),
        )
    )
    return set(rows)


async def record_moment_views(
    session: AsyncSession,
    moment_ids: list[UUID],
    user_id: UUID | None,
    guest_id: UUID | None,
    *,
    status: str = "SEEN",
) -> int:
    if status not in {"SEEN", "SKIPPED"}:
        status = "SEEN"
    return await _write_moment_views(session, moment_ids, user_id, guest_id, status)


async def mark_view_answered(
    session: AsyncSession,
    moment_id: UUID,
    user_id: UUID | None,
    guest_id: UUID | None,
) -> None:
    await _write_moment_views(session, [moment_id], user_id, guest_id, "ANSWERED")


async def _write_moment_views(
    session: AsyncSession,
    ids: list[UUID],
    user_id: UUID | None,
    guest_id: UUID | None,
    status: str,
) -> int:
    if not ids or not (user_id or guest_id):
        return 0
    # The impression request and the response request commonly reach the API together.
    # Match the partial unique indexes from migration 0018, and ignore IDs from stale caches.
    table = cast(Table, MomentView.__table__)
    col = table.c
    actor_column = col.user_id if user_id else col.guest_session_id
    now = datetime.now(UTC)
    stamp = literal(now, col.seen_at.type)
    stmt = insert(table).from_select(
        ["moment_id", actor_column.name, "seen_at", "first_seen_at", "last_seen_at", "interaction_status",
         "skipped_at", "answered_at", "impression_count"],
        select(
            Moment.id, literal(user_id or guest_id, actor_column.type), stamp, stamp, stamp, literal(status),
            literal(now if status == "SKIPPED" else None, col.skipped_at.type),
            literal(now if status == "ANSWERED" else None, col.answered_at.type), literal(1),
        )
        .where(Moment.id.in_(set(ids)), Moment.status.in_(("live", "closed", "retired")))
        .order_by(Moment.id),
    )
    # SKIPPED is the follow-up to the same impression, not a second impression.
    updates: dict[str, Any] = {
        "first_seen_at": case((col.interaction_status == "FETCHED", stamp),
                              else_=func.coalesce(col.first_seen_at, col.seen_at)),
        "last_seen_at": func.greatest(col.last_seen_at, stamp),
        "impression_count": case(
            (col.interaction_status == "FETCHED", 1),
            else_=col.impression_count + int(status == "SEEN"),
        ),
    }
    if status == "ANSWERED":
        updates.update(interaction_status="ANSWERED", answered_at=func.coalesce(col.answered_at, stamp))
    elif status == "SKIPPED":
        updates.update(
            interaction_status=case((col.interaction_status == "ANSWERED", "ANSWERED"), else_="SKIPPED"),
            skipped_at=case((col.interaction_status == "ANSWERED", col.skipped_at), else_=stamp),
        )
    else:
        updates["interaction_status"] = case(
            (col.interaction_status == "FETCHED", "SEEN"), else_=col.interaction_status
        )
    result = await session.execute(stmt.on_conflict_do_update(
        index_elements=[col.moment_id, actor_column],
        index_where=actor_column.is_not(None),
        set_=updates,
    ).returning(col.moment_id))
    return len(result.scalars().all())


async def view_last_seen(
    session: AsyncSession, moment_ids: list[UUID], user_id: UUID | None, guest_id: UUID | None
) -> dict[UUID, datetime]:
    if not moment_ids or not (user_id or guest_id):
        return {}
    owner = await _history_owner(session, MomentView, user_id, guest_id)
    if owner is None:
        return {}
    rows = await session.execute(
        select(MomentView.moment_id, MomentView.first_seen_at, MomentView.seen_at).where(
            MomentView.moment_id.in_(moment_ids), owner
        )
    )
    return {moment_id: (last_seen or seen) for moment_id, last_seen, seen in rows}


def moment_feed_tier(
    moment: Moment,
    *,
    answered: set[UUID],
    seen: set[UUID],
    now: datetime,
    reused: set[UUID] | None = None,
) -> str:
    if moment.id in answered:
        return "played"
    if moment.id in seen:
        return "seen"
    if reused and moment.id in reused:
        # A new row of an earlier concept is reusable inventory, not newly generated.
        return "backlog"
    if _moment_is_fresh(moment, now):
        return "fresh"
    return "backlog"


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _history_owner(session: AsyncSession, model, user_id: UUID | None, guest_id: UUID | None):
    """Match this actor, including guest sessions converted at sign-in."""
    guests = await actor_guest_ids(session, user_id, guest_id)
    clauses = []
    if user_id:
        clauses.append(model.user_id == user_id)
    if guests:
        clauses.append(model.guest_session_id.in_(guests))
    if not clauses:
        return None
    return or_(*clauses)


async def recently_seen_ids(
    session: AsyncSession,
    moment_ids: list[UUID],
    user_id: UUID | None,
    guest_id: UUID | None,
    since: datetime,
) -> set[UUID]:
    if not moment_ids or not (user_id or guest_id):
        return set()
    owner = await _history_owner(session, MomentView, user_id, guest_id)
    if owner is None:
        return set()
    rows = await session.execute(
        select(MomentView.moment_id, MomentView.last_seen_at, MomentView.seen_at).where(
            MomentView.moment_id.in_(moment_ids), owner
        )
    )
    return {
        moment_id
        for moment_id, last_seen, seen_at in rows
        if _as_utc(last_seen or seen_at) >= since
    }


async def answered_times(
    session: AsyncSession, moment_ids: list[UUID], user_id: UUID | None, guest_id: UUID | None
) -> dict[UUID, datetime]:
    if not moment_ids or not (user_id or guest_id):
        return {}
    owner = await _history_owner(session, Response, user_id, guest_id)
    if owner is None:
        return {}
    rows = await session.execute(
        select(Response.moment_id, Response.created_at).where(Response.moment_id.in_(moment_ids), owner)
    )
    return {moment_id: created for moment_id, created in rows}


async def category_activity_scores(
    session: AsyncSession, user_id: UUID | None, guest_id: UUID | None, *, before: datetime
) -> dict[UUID, float]:
    """Share of this actor's answers by category, from recorded responses."""
    if not (user_id or guest_id):
        return {}
    owner = await _history_owner(session, Response, user_id, guest_id)
    if owner is None:
        return {}
    rows = await session.execute(
        select(Moment.category_id)
        .join(Response, Response.moment_id == Moment.id)
        .where(owner, Response.created_at < before)
    )
    counts: dict[UUID, int] = {}
    total = 0
    for (category_id,) in rows:
        counts[category_id] = counts.get(category_id, 0) + 1
        total += 1
    view_owner = await _history_owner(session, MomentView, user_id, guest_id)
    if view_owner is None:
        view_owner = MomentView.user_id == user_id if user_id else MomentView.guest_session_id == guest_id
    view_rows = await session.execute(
        select(Moment.category_id, MomentView.interaction_status)
        .join(MomentView, MomentView.moment_id == Moment.id)
        .where(
            view_owner,
            func.coalesce(MomentView.first_seen_at, MomentView.seen_at) < before,
            MomentView.interaction_status != "FETCHED",
        )
    )
    try:
        view_list = list(view_rows)
    except TypeError:
        view_list = []
    for category_id, status in view_list:
        if not isinstance(category_id, UUID):
            continue
        weight = 0 if status == "SKIPPED" else 1
        counts[category_id] = counts.get(category_id, 0) + weight
        total += weight
    if not total:
        return {}
    return {category_id: count / total for category_id, count in counts.items()}


async def answered_moment_ids(
    session: AsyncSession, moment_ids: list[UUID], user_id: UUID | None, guest_id: UUID | None
) -> set[UUID]:
    if not moment_ids or not (user_id or guest_id):
        return set()
    owner = await _history_owner(session, Response, user_id, guest_id)
    if owner is None:
        return set()
    rows = await session.scalars(select(Response.moment_id).where(Response.moment_id.in_(moment_ids), owner))
    return set(rows)


async def my_option_ids(
    session: AsyncSession, moment_ids: list[UUID], user_id: UUID | None, guest_id: UUID | None
) -> dict[UUID, UUID]:
    if not moment_ids or not (user_id or guest_id):
        return {}
    owner = await _history_owner(session, Response, user_id, guest_id)
    if owner is None:
        return {}
    rows = await session.execute(
        select(Response.moment_id, Response.option_id).where(Response.moment_id.in_(moment_ids), owner)
    )
    return {moment_id: option_id for moment_id, option_id in rows}


async def build_feed(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_id: UUID | None,
    limit: int = 10,
    cursor: str | None = None,
    rng: random.Random | None = None,
    lang: str | None = None,
) -> dict:
    """One page of the endless feed in priority mix order: trivia → game → poll → repeat.

    Live moments are ranked unanswered-first within each kind; categories round-robin so the feed
    does not dump one topic then the next. The cursor continues (and reshuffles when a stream ends).
    """
    rng = rng or random.Random()
    new_seed = lambda: rng.getrandbits(31)  # noqa: E731
    now = datetime.now(UTC)
    position = FeedCursor.decode(cursor) if cursor else None
    now_micros = int(now.timestamp()) * 1_000_000 + now.microsecond
    if position and position.session_start:
        stamp = position.session_start
        if stamp <= 253402300799:  # Older API cursors stored seconds.
            stamp *= 1_000_000
        if stamp > now_micros:
            position = None
        else:
            session_start = datetime.fromtimestamp(stamp // 1_000_000, UTC).replace(microsecond=stamp % 1_000_000)
    if position is None:
        cursor = None
        position = FeedCursor(new_seed(), 0, new_seed(), 0, new_seed(), 0, 0, now_micros)
        session_start = now
    elif position.session_start == 0:
        position = FeedCursor(
            position.quiz_seed,
            position.quiz_offset,
            position.poll_seed,
            position.poll_offset,
            position.game_seed,
            position.game_offset,
            position.phase,
            now_micros,
        )
        session_start = now
    interests = await interest_ids(session, user_id, guest_id)
    windows = await active_window_ids(session, at=session_start)
    loaded = await load_live_moments(session, lang=lang)
    loaded = [moment for moment in loaded if moment_available(moment)]
    if cursor:
        loaded = [
            m for m in loaded
            if (not m.starts_at or _as_utc(m.starts_at) <= session_start)
            and (getattr(m, "created_at", None) is None or _as_utc(m.created_at) <= session_start)
        ]
    # Expired cards are already excluded by the query. Valid evergreen cards remain eligible
    # and rank below fresher cards inside the same interaction priority.
    # Preference picks are the pool. Unselected categories stay out.
    # Word puzzles follow the same selected-category rule for users and guests.
    if interests:
        selected_slugs = {
            str(getattr(getattr(moment, "category", None), "slug", "") or "")
            for moment in loaded
            if moment.category_id in interests
        }
        moments = [
            moment
            for moment in loaded
            if moment.category_id in interests and word_puzzle_allowed(moment, selected_slugs)
        ]
    else:
        moments = loaded
    # Suppression follows exposures recorded before this scroll began, so pages already
    # laid out keep their positions while later sessions leave seen concepts out.
    exposure_cutoff = session_start if cursor else None
    all_exposures = await exposed_moments(session, user_id, guest_id)
    exposures = [
        exposure
        for exposure in all_exposures
        if exposure_cutoff is None or exposure[2] is None or _as_utc(exposure[2]) < exposure_cutoff
    ]
    # Exposures recorded while this scroll is in progress are skipped when a page is
    # emitted. They stay in the ordered sequence so cursor offsets keep their positions.
    session_exposures = [
        record
        for record, _state, when in all_exposures
        if exposure_cutoff is not None and when is not None and _as_utc(when) >= exposure_cutoff
    ]
    exposed_records = [record for record, _state, _when in exposures]
    exposed_ids = {record.id for record in exposed_records}
    history = await concept_history(session) if loaded else []
    history_index = ConceptIndex(history)

    def moment_record(m: Moment) -> ContentRecord:
        category = getattr(getattr(m, "category", None), "slug", None)
        details = getattr(m, "quality_details", None)
        details = details if isinstance(details, dict) else {}
        return ContentRecord(
            id=str(m.id),
            kind="moment",
            prompt=m.prompt or "",
            language=getattr(m, "content_lang", None) or "en",
            category=category,
            created_at=getattr(m, "created_at", None),
            status=m.status,
            concept_id=getattr(m, "content_concept_id", None),
            prompt_hi=getattr(m, "prompt_hi", None),
            content_class=getattr(m, "content_class", None),
            ends_at=getattr(m, "ends_at", None),
            quality_score=getattr(m, "quality_score", None),
            last_verified_at=getattr(m, "last_verified_at", None),
            source_reference=getattr(m, "source_reference", None),
            quality_outcome=details.get("outcome"),
            editorial_status=details.get("editorialStatus"),
        )

    records = {m.id: moment_record(m) for m in moments}
    answered = await answered_moment_ids(session, [m.id for m in loaded], user_id, guest_id)
    seen = await seen_moment_ids(session, [m.id for m in loaded], user_id, guest_id)
    last_seen = await view_last_seen(session, [m.id for m in loaded], user_id, guest_id)
    answered_at = await answered_times(session, [m.id for m in loaded], user_id, guest_id)
    # Interactions recorded during this scroll do not move cards between priority groups.
    ranking_seen = {
        mid for mid in seen if mid not in last_seen or _as_utc(last_seen[mid]) < session_start
    }
    ranking_answered = {
        mid for mid in answered if mid not in answered_at or _as_utc(answered_at[mid]) < session_start
    }
    loaded_by_id = {m.id: m for m in loaded}
    for record, state, _when in exposures:
        try:
            mid = UUID(record.id)
        except ValueError:
            continue
        if mid not in loaded_by_id:
            continue
        if state == "ANSWERED":
            ranking_answered.add(mid)
        elif view_suppresses(state):
            ranking_seen.add(mid)
    prior_ids = ranking_seen | ranking_answered
    for mid in prior_ids:
        if mid in loaded_by_id:
            exposed_records.append(moment_record(loaded_by_id[mid]))
            exposed_ids.add(str(mid))
    suppressed: set[UUID] = set()
    reused: set[UUID] = set()
    kept_concepts: list[ContentRecord] = []
    for m in sorted(moments, key=lambda item: (getattr(item, "created_at", None) is None, str(item.id))):
        record = records[m.id]
        if not reuse_eligibility(record, now=now).eligible:
            suppressed.add(m.id)
            continue
        # Answered cards stay off the feed. The exact seen or skipped card can return
        # after today's new cards; an unseen copy of that same concept cannot.
        if m.id in ranking_answered:
            suppressed.add(m.id)
            continue
        if m.id in ranking_seen:
            if history_index.earlier(record) is not None:
                reused.add(m.id)
            continue
        if any(same_concept(record, seen_record) for seen_record in exposed_records):
            suppressed.add(m.id)
            continue
        if any(same_concept(record, kept) for kept in kept_concepts):
            suppressed.add(m.id)
            continue
        kept_concepts.append(record)
        if history_index.earlier(record) is not None:
            reused.add(m.id)
    moments = [m for m in moments if m.id not in suppressed]
    answered_during_session = {
        str(mid)
        for mid in answered
        if mid in answered_at and _as_utc(answered_at[mid]) >= session_start and cursor
    }
    if cursor:
        session_ids = {record.id for record in session_exposures}
        session_ids.update(
            str(mid)
            for mid in seen
            if mid in last_seen and _as_utc(last_seen[mid]) >= session_start
        )
        session_records = list(session_exposures)
        session_records.extend(
            moment_record(loaded_by_id[mid]) for mid in seen if str(mid) in session_ids and mid in loaded_by_id
        )
        for moment_id in answered_during_session:
            if UUID(moment_id) in loaded_by_id:
                session_records.append(moment_record(loaded_by_id[UUID(moment_id)]))
        for m in moments:
            record = records[m.id]
            if record.id in session_ids or any(same_concept(record, seen_record) for seen_record in session_records):
                answered_during_session.add(str(m.id))
    snapshots_all = {}
    category_activity = await category_activity_scores(session, user_id, guest_id, before=session_start)
    by_id = {m.id: m for m in moments}
    cooldown_cutoff = session_start - timedelta(minutes=30)
    recent_seen = await recently_seen_ids(session, [m.id for m in loaded], user_id, guest_id, cooldown_cutoff)
    response_counts = dict((moment_id, count) for moment_id, count in (await session.execute(
        select(Response.moment_id, func.count()).where(
            Response.moment_id.in_(by_id), Response.created_at < session_start
        ).group_by(Response.moment_id)
    ))) if by_id else {}
    most_responses = max(response_counts.values(), default=1)

    def score_for(m: Moment) -> float:
        starts = _as_utc(m.starts_at) if m.starts_at else None
        from app.modules.runtime_config.store import current_config

        reuse_hours = float(current_config()["freshness"]["reuseHours"] or 72)
        age_hours = (session_start - starts).total_seconds() / 3600 if starts else reuse_hours
        freshness = max(0.0, 1.0 - max(age_hours, 0) / reuse_hours)
        if m.content_window_id and m.content_window_id in windows:
            freshness = min(1.0, freshness + 0.1)
        interest = 1.0 if m.category_id in interests else 0.0
        engagement = response_counts.get(m.id, 0) / most_responses
        personalization = category_activity.get(m.category_id, 0.0)
        # Small exploration share keeps categories without prior activity eligible.
        if personalization == 0 and category_activity:
            personalization = 0.1
        return weighted_score(
            freshness=freshness,
            interest=interest,
            engagement=engagement,
            diversity=1.0,
            personalization=personalization,
        )

    base_scores = {
        str(m.id): score_for(m) - 10.0 * novelty_tier(records[m.id], reused=m.id in reused)
        for m in sorted(moments, key=lambda m: str(m.id))
    }

    def _moment_fmt(m: Moment) -> str:
        return "quiz" if getattr(m, "scoring_mode", None) == "correct_option" else "poll"

    def category_of(item: RankedItem) -> str:
        return str(by_id[UUID(item.id)].category_id)

    def topic_of(item: RankedItem) -> str:
        moment = by_id[UUID(item.id)]
        if getattr(moment, "topic_id", None):
            return f"topic:{moment.topic_id}"
        if getattr(moment, "content_concept_id", None):
            return f"concept:{moment.content_concept_id}"
        return ""

    def rank_group(seed: int, fmt: str, group: str) -> list[RankedItem]:
        jitter = random.Random(seed)
        pool: list[RankedItem] = []
        for mid, base in base_scores.items():
            moment_id = UUID(mid)
            moment = by_id[moment_id]
            if _moment_fmt(moment) != fmt:
                continue
            is_answered = moment_id in ranking_answered
            is_seen = moment_id in ranking_seen
            if group == "unseen" and (is_answered or is_seen):
                continue
            if group == "seen" and (is_answered or not is_seen):
                continue
            if group == "answered":
                if not is_answered or fmt == "quiz":
                    continue
            penalty = 0.05 if group == "seen" and moment_id in recent_seen else 0.0
            pool.append(RankedItem(kind="moment", id=mid, score=base - penalty + jitter.uniform(0, 0.001)))
        pool.sort(key=lambda item: item.score, reverse=True)
        return diversify(pool, category_of, topic_of)

    def rank_format(seed: int, fmt: str) -> list[RankedItem]:
        """Category round-robin for one card kind (quiz or poll).

        Unanswered cards always form a full first pass; answered cards only appear after every
        unanswered moment of this kind is queued. Jitter is assigned once per moment id (stable mid
        order) so a mid-feed cursor stays coherent when the answered set grows between pages.
        """
        jitter = random.Random(seed)
        scored = [
            RankedItem(kind="moment", id=mid, score=base + jitter.uniform(0, MOMENT_JITTER))
            for mid, base in base_scores.items()
            if _moment_fmt(by_id[UUID(mid)]) == fmt
        ]

        def interleave(pool: list[RankedItem]) -> list[RankedItem]:
            if not pool:
                return []
            by_cat: dict[str, list[RankedItem]] = {}
            for item in pool:
                m = by_id[UUID(item.id)]
                by_cat.setdefault(str(m.category_id), []).append(item)
            for rows in by_cat.values():
                rows.sort(key=lambda x: x.score, reverse=True)
            # Seed-only shuffle so tier size (answered vs not) does not reshuffle categories.
            mix = random.Random(seed)
            cat_ids = list(by_cat.keys())
            mix.shuffle(cat_ids)
            ranked: list[RankedItem] = []
            while any(by_cat[c] for c in cat_ids):
                for c in cat_ids:
                    rows = by_cat[c]
                    if rows:
                        ranked.append(rows.pop(0))
            return ranked

        unseen = [
            item
            for item in scored
            if UUID(item.id) not in answered and UUID(item.id) not in seen
        ]
        seen_open = [
            item
            for item in scored
            if UUID(item.id) not in answered and UUID(item.id) in seen
        ]
        def _fresh(item: RankedItem) -> bool:
            return _moment_is_fresh(by_id[UUID(item.id)], now)

        fresh_unseen = [item for item in unseen if _fresh(item)]
        fresh_seen = [item for item in seen_open if _fresh(item)]
        older_unseen = [item for item in unseen if not _fresh(item)]
        # The current live batch comes first: unseen, then skipped. Older cards that
        # are still live, unexpired, and unseen follow it, so a viewer reaches
        # "caught up" only after the eligible unplayed content is used.
        # Already-played cards stay out of the stream.
        return interleave(fresh_unseen) + interleave(fresh_seen) + interleave(older_unseen)

    # Interest picks scope trivia, polls, and mapped mini-games. Arcade games with no
    # category stay available. Unselected question games stay out of the feed.
    games = list(
        await session.scalars(
            select(MiniGame).where(MiniGame.status == "enabled").order_by(MiniGame.sort_order, MiniGame.key)
        )
    )
    interest_slugs_for_games = await interest_slugs(session, user_id, guest_id) if interests else set()
    games = [
        game
        for game in games
        if game_available(str(game.key), getattr(game, "engine", None))
        and game_matches_interests(str(game.key), getattr(game, "engine", None), interest_slugs_for_games)
    ]
    # Mini-game cards use the same per-user history check as moment cards. Interactions
    # from before this scroll decide eligibility, so later pages keep their positions.
    game_history = await game_last_interactions(session, user_id, guest_id, before=session_start)
    game_locale = "hi-IN" if _wants_hindi(lang) else "en-IN"
    exhausted = await exhausted_game_keys(session, games, game_history, locale=game_locale)
    games = select_eligible_games(
        games,
        game_history,
        session_start,
        other_content_available=bool(moments),
        exhausted_keys=exhausted,
    )
    if loaded:
        snapshots_all = {
            getattr(snap, "moment_id", None): snap
            for snap in await session.scalars(
                select(CrowdSnapshot).where(CrowdSnapshot.moment_id.in_([m.id for m in loaded]))
            )
            if getattr(snap, "moment_id", None) is not None
        }

    def rank_games(seed: int) -> list[RankedItem]:
        rotated = rotate_games(games, lambda g: getattr(g, "engine", None), random.Random(seed))
        return [
            RankedItem(
                kind="mini_game",
                id=g.key,
                score=float(100 - g.sort_order),
                engine=getattr(g, "engine", None) or "",
            )
            for g in rotated
        ]

    ordered, next_cursor, caught_up = fill_priority_page(
        groups=[
            (
                rank_group(position.quiz_seed, "quiz", "unseen"),
                rank_group(position.poll_seed, "poll", "unseen"),
                rank_games(position.game_seed),
            ),
            # After today's new cards, this viewer can revisit cards they saw or skipped
            # and have not answered. Answered cards stay out of the feed.
            (
                rank_group(position.quiz_seed, "quiz", "seen"),
                rank_group(position.poll_seed, "poll", "seen"),
                [],
            ),
        ],
        cursor=position,
        limit=limit,
        skip_ids=answered_during_session,
    )

    shown_ids = [UUID(i.id) for i in ordered if i.kind == "moment"]
    snapshots = {mid: snap for mid, snap in snapshots_all.items() if mid in set(shown_ids)}
    mine = await my_option_ids(session, shown_ids, user_id, guest_id)
    tag_map = await tags_for_moments(session, shown_ids)
    engagement = await engagement_for(session, shown_ids, user_id, guest_id)
    shown_games = [i.id for i in ordered if i.kind == "mini_game"]
    game_engagement = await game_engagement_for(session, shown_games, user_id, guest_id)
    game_map = {g.key: g for g in games}
    items: list[dict] = []
    for item in ordered:
        if item.kind == "moment":
            m = by_id[UUID(item.id)]
            my_option = mine.get(m.id)
            payload = serialize_moment(
                m,
                snapshots.get(m.id),
                my_option,
                tags=tag_map.get(m.id, []),
                reveal_correct=my_option is not None and m.scoring_mode == "correct_option",
                lang=lang,
            )
            payload["feedTier"] = moment_feed_tier(
                m, answered=ranking_answered, seen=ranking_seen, now=now, reused=reused
            )
            payload["engagement"] = engagement.get(m.id) or dict(EMPTY_ENGAGEMENT)
            items.append(payload)
        else:
            g = game_map[item.id]
            # Only games that passed history, exhaustion, and interest filtering are serialized.
            payload = serialize_game(g, eligible=str(g.key) in game_map)
            payload["engagement"] = game_engagement.get(g.key) or dict(EMPTY_ENGAGEMENT)
            items.append(payload)
    import logging

    logging.getLogger("maja.feed").info(
        "feed_served items=%s moments=%s unseen=%s cursor=%s",
        len(items),
        len(shown_ids),
        sum(1 for item in items if item.get("feedTier") in {"fresh", "backlog"}),
        bool(next_cursor),
    )
    return {
        "items": items,
        "cursor": next_cursor.encode() if next_cursor else None,
        "caughtUp": caught_up,
    }


def serialize_game(g: MiniGame, *, eligible: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": "mini_game",
        "key": g.key,
        "title": g.title,
        "blurb": g.blurb,
        "config": apply_runtime_game_config(g.key, g.config or {}),
    }
    if getattr(g, "engine", None):
        out["engine"] = g.engine
        out["variation"] = g.variation
    identity = game_identity(g)
    out["genre"] = identity.genre
    out["deliveryFormat"] = identity.delivery_format
    out["contentId"] = identity.content_id
    out["eligible"] = eligible
    return out


def serialize_moment(
    m: Moment,
    snap: CrowdSnapshot | None,
    my_option_id: UUID | None,
    *,
    tags: list[dict] | None = None,
    reveal_correct: bool = False,
    lang: str | None = None,
) -> dict:
    options = sorted(m.options, key=lambda o: o.sort_order)
    correct_id = None
    if reveal_correct and m.scoring_mode == "correct_option":
        for o in options:
            if o.is_correct:
                correct_id = str(o.id)
                break
    content_lang = (getattr(m, "content_lang", None) or "en").strip().lower()
    prompt = _localized_copy(m.prompt, getattr(m, "prompt_hi", None), content_lang, lang)

    def _option_label(o: Any) -> str:
        return _localized_copy(o.label, getattr(o, "label_hi", None), content_lang, lang)

    from app.modules.content.media import (
        public_option_meta,
        public_prompt_meta,
        stored_media,
        withheld_from_client,
    )

    details = getattr(m, "quality_details", None)
    media = stored_media(details)
    prompt_url = media_url(m.prompt_image_key)
    media_fields: dict[str, Any] = {}
    option_meta = {o.sort_order: public_option_meta(details, o.sort_order, o.image_key) for o in options} if media else {}
    withheld: set[int] = set()
    if media:
        prompt_meta = public_prompt_meta(details, m.prompt_image_key) if prompt_url else None
        status = media.get("status")
        hide_prompt = withheld_from_client(prompt_meta)
        if any(withheld_from_client(meta) for meta in option_meta.values()):
            # Tiles are shown as a set or not at all.
            withheld = {order for order, meta in option_meta.items() if meta}
        if hide_prompt:
            prompt_url = prompt_meta = None
        if (hide_prompt or withheld) and not prompt_url and not any(
                o.image_key and o.sort_order not in withheld for o in options):
            status = "fallback"
        media_fields["promptImage"] = prompt_meta
        media_fields["imageStatus"] = status
        media_fields["imageRequired"] = media.get("requirement") == "required"
        media_fields["contentFormat"] = getattr(m, "content_format", None)

    def _option_media(o: Any) -> dict[str, Any]:
        if o.sort_order in withheld:
            return {"imageUrl": None}
        meta = option_meta.get(o.sort_order)
        return {"imageUrl": media_url(o.image_key), **({"image": meta} if meta else {})}

    return {
        "type": "moment",
        "id": str(m.id),
        "cardType": m.type,
        "prompt": prompt,
        "promptImageUrl": prompt_url,
        **media_fields,
        "promptVideoUrl": getattr(m, "prompt_video_url", None) or None,
        "scoringMode": m.scoring_mode,
        "tags": tags or [],
        "category": {"slug": m.category.slug, "name": m.category.name} if m.category else None,
        "status": m.status,
        "startsAt": m.starts_at.isoformat() if m.starts_at else None,
        "endsAt": m.ends_at.isoformat() if m.ends_at else None,
        "options": [
            {
                "id": str(o.id),
                "label": _option_label(o),
                **_option_media(o),
                "sortOrder": o.sort_order,
            }
            for o in options
        ],
        "myOptionId": str(my_option_id) if my_option_id else None,
        "result": serialize_snapshot(m.id, snap, correct_option_id=correct_id) if snap or correct_id else (
            {"correctOptionId": correct_id, "totalResponses": 0, "optionCounts": {}} if correct_id else None
        ),
    }


def serialize_snapshot(
    moment_id: UUID,
    snap: CrowdSnapshot | None,
    *,
    correct_option_id: str | None = None,
) -> dict | None:
    if snap is None and not correct_option_id:
        return None
    if snap is None:
        return {
            "event": "crowd.snapshot",
            "momentId": str(moment_id),
            "version": 0,
            "generatedAt": None,
            "totalResponses": 0,
            "optionCounts": {},
            "joinedLastMinute": 0,
            "volumeState": "nascent",
            "correctOptionId": correct_option_id,
        }
    return {
        "event": "crowd.snapshot",
        "momentId": str(moment_id),
        "version": snap.version,
        "generatedAt": snap.generated_at.isoformat() if snap.generated_at else None,
        "totalResponses": snap.total_responses,
        "optionCounts": snap.option_counts,
        "joinedLastMinute": snap.joined_last_minute,
        "volumeState": snap.volume_state or volume_state(snap.total_responses),
        "correctOptionId": correct_option_id,
    }


async def my_response(
    session: AsyncSession, moment_id: UUID, user_id: UUID | None, guest_id: UUID | None
) -> Response | None:
    stmt = select(Response).where(Response.moment_id == moment_id)
    if user_id:
        stmt = stmt.where(Response.user_id == user_id)
    elif guest_id:
        stmt = stmt.where(Response.guest_session_id == guest_id)
    else:
        return None
    return await session.scalar(stmt)


async def friends_on_moment(
    session: AsyncSession, viewer_id: UUID, moment_id: UUID
) -> list[dict]:
    """Server-side privacy: never return Private responses."""
    pairs = await session.scalars(
        select(Friendship).where(
            Friendship.status == "accepted",
            or_(Friendship.user_a == viewer_id, Friendship.user_b == viewer_id),
        )
    )
    friend_ids: list[UUID] = []
    for f in pairs:
        friend_ids.append(f.user_b if f.user_a == viewer_id else f.user_a)
    if not friend_ids:
        return []
    rows = await session.execute(
        select(Response, Profile, ResponseVisibility)
        .join(Profile, Profile.user_id == Response.user_id)
        .outerjoin(
            ResponseVisibility,
            and_(
                ResponseVisibility.user_id == Response.user_id,
                ResponseVisibility.moment_id == moment_id,
            ),
        )
        .where(Response.moment_id == moment_id, Response.user_id.in_(friend_ids))
    )
    out = []
    for response, profile, vis_row in rows:
        default_vis = profile.default_visibility
        vis = vis_row.visibility if vis_row else default_vis
        if vis == "private":
            continue
        if vis == "friends" or vis == "public":
            out.append(
                {
                    "userId": str(profile.user_id),
                    "displayName": profile.display_name,
                    "avatarKey": profile.avatar_key,
                    "optionId": str(response.option_id),
                }
            )
    return out[:8]

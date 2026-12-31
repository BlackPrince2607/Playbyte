"""Single-entry reads for the CMS content library.

The lifecycle fields of an entry depend on other records that share its concept.
Instead of building the whole library, these reads load the requested record and
only the records that can share its concept. The SQL filters mirror the matching
rules in ``app.modules.content.freshness``; ``annotate_library`` still makes the
final decision, so the result equals the entry from the full library build.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cms import editorial as ed
from app.modules.content import freshness
from app.modules.content.lifecycle import normalize_text

_SYNONYMS: dict[str, str] = dict(freshness._SYNONYMS)
_STOPWORDS: list[str] = sorted(freshness._STOPWORDS)
_SYNONYMS_JSON = json.dumps(_SYNONYMS)
# Relaxed slightly so float rounding in SQL can never drop a real match.
_THRESHOLD = float(inspect.signature(freshness.equivalent_wording).parameters["threshold"].default) - 1e-9

_WORD_CHARS = "a-z0-9\u0900-\u097f"
_DIGIT_CHARS = "0-9\u0966-\u096f"
# Every character Python's str.strip() removes.
_WHITESPACE = "".join(
    chr(code)
    for code in (
        *range(0x09, 0x0E), *range(0x1C, 0x21), 0x85, 0xA0, 0x1680,
        *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000,
    )
)
_MAX_PREFILTER_TOKENS = 40


def _fold(expr: str) -> str:
    """Lowercase like Python for every character normalize_text keeps, on any collation."""
    return f"lower(replace(replace(coalesce({expr}, ''), '\u0130', 'i '), '\u212a', 'k') COLLATE \"C\")"


def _normalize(expr: str) -> str:
    """SQL equivalent of lifecycle.normalize_text."""
    return f"btrim(regexp_replace({_fold(expr)}, '[^{_WORD_CHARS}]+', ' ', 'g'))"


def _nonblank(expr: str) -> str:
    return f"btrim(coalesce({expr}, ''), CAST(:ws AS text)) <> ''"


def _equals_normalized(expr: str, name: str, value: str, params: dict[str, Any], when: str = "true") -> str:
    """Exact normalized match, guarded by a cheap substring test."""
    if not value:
        return f"({when} AND {_fold(expr)} !~ '[{_WORD_CHARS}]')"
    params[name] = value
    params[f"{name}_probe"] = max(value.split(" "), key=len)
    return (
        f"(CASE WHEN strpos({_fold(expr)}, CAST(:{name}_probe AS text)) > 0 AND {when} "
        f"THEN {_normalize(expr)} = CAST(:{name} AS text) ELSE false END)"
    )


def _key_language(language: str | None) -> str:
    return "hi" if (language or "en").lower().startswith("hi") else "en"


_MOMENT_KEY_LANGUAGE = (
    "(CASE WHEN left(lower(replace(coalesce(m.content_lang, ''), '\u0130', 'i') COLLATE \"C\"), 2) = 'hi' "
    "THEN 'hi' ELSE 'en' END)"
)

_MOMENT_PEER_COLUMNS = """
    m.id, m.prompt, m.prompt_hi, m.content_lang, m.content_concept_id, m.created_at,
    c.slug AS category_slug
"""
_ITEM_PEER_COLUMNS = """
    i.id, i.type, i.locale, i.answer, i.content_concept_id, i.created_at, i.updated_at,
    CASE WHEN coalesce(i.answer, '') = '' THEN i.attributes END AS attributes
"""


def _item_text() -> str:
    """The text annotate_library uses to identify a game item."""
    branches = []
    for key in ("prompt", "question", "text", "title"):
        value = f"(i.attributes ->> '{key}')"
        branches.append(f"WHEN jsonb_typeof(i.attributes -> '{key}') = 'string' AND {_nonblank(value)} THEN {value}")
    return f"coalesce(nullif(i.answer, ''), CASE {' '.join(branches)} END, i.id)"


def _item_window() -> str:
    limit = int(ed.ITEM_LIBRARY_LIMIT)
    return (
        f"(CASE WHEN EXISTS (SELECT 1 FROM content_items OFFSET {limit} LIMIT 1) "
        f"THEN i.id IN (SELECT w.id FROM content_items w ORDER BY w.updated_at DESC LIMIT {limit}) "
        "ELSE true END)"
    )


@dataclass(frozen=True)
class MomentCriteria:
    """What another record needs to share a concept with one moment."""

    id: UUID
    concept_id: str | None
    # (key language, normalized text) pairs from freshness.concept_keys.
    prompt_keys: tuple[tuple[str, str], ...]
    language: str
    category: str
    category_id: UUID | None
    tokens: frozenset[str]

    @property
    def digit_tokens(self) -> frozenset[str]:
        return frozenset(token for token in self.tokens if token.isdigit())


@dataclass(frozen=True)
class ItemCriteria:
    """What another record needs to share a concept with one game item."""

    id: str
    concept_id: str | None
    item_type: str
    sibling_ids: tuple[str, ...]
    answer_key: str | None


def moment_criteria(row: dict[str, Any]) -> MomentCriteria:
    prompt = row.get("prompt") or ""
    language = row.get("content_lang") or "en"
    keys = [(_key_language(language), normalize_text(prompt))]
    prompt_hi = row.get("prompt_hi")
    if (prompt_hi or "").strip():
        hindi = ("hi", normalize_text(prompt_hi))
        if hindi not in keys:
            keys.append(hindi)
    return MomentCriteria(
        id=row["id"],
        concept_id=row.get("content_concept_id") or None,
        prompt_keys=tuple(keys),
        language=language,
        category=row.get("category_slug") or "",
        category_id=row.get("category_id"),
        tokens=freshness.semantic_tokens(prompt),
    )


def item_text(row: dict[str, Any]) -> str:
    return str(row.get("answer") or ed.item_prompt(row) or row["id"])


def item_criteria(row: dict[str, Any]) -> ItemCriteria:
    item_id = str(row["id"])
    base = item_id[:-3] if item_id.endswith(".hi") else item_id
    text = item_text(row)
    return ItemCriteria(
        id=item_id,
        concept_id=row.get("content_concept_id") or None,
        item_type=row.get("type") or "",
        sibling_ids=tuple(sorted({base, f"{base}.hi"} - {item_id})),
        answer_key=normalize_text(text) if text.strip() else None,
    )


def _surface_forms(token: str) -> list[str]:
    forms = [form for form, target in _SYNONYMS.items() if target == token]
    if _SYNONYMS.get(token, token) == token:
        forms.append(token)
    return sorted(forms)


def _wording_candidates(criteria: MomentCriteria, params: dict[str, Any]) -> str:
    """Subquery of moment ids whose wording can be equivalent to the target's."""
    tokens = sorted(criteria.tokens)
    digits = sorted(criteria.digit_tokens)
    params.update(
        language=criteria.language,
        tokens=tokens,
        token_count=len(tokens),
        digit_tokens=digits,
        digit_count=len(digits),
        synonyms=_SYNONYMS_JSON,
        stopwords=_STOPWORDS,
        threshold=_THRESHOLD,
    )
    if criteria.category and criteria.category_id is not None:
        params["category_id"] = criteria.category_id
        bucket = "m.category_id = :category_id"
    else:
        params["category"] = criteria.category
        bucket = "coalesce(c.slug, '') = CAST(:category AS text)"
    bucket += " AND coalesce(nullif(m.content_lang, ''), 'en') = CAST(:language AS text)"

    folded = _fold("m.prompt")

    def present(token: str, index: str) -> str:
        checks = []
        for position, form in enumerate(_surface_forms(token)):
            name = f"w{index}_{position}"
            params[name] = form
            checks.append(f"strpos({folded}, CAST(:{name} AS text)) > 0")
        return "(" + " OR ".join(checks) + ")"

    guards = [present(token, f"d{index}") for index, token in enumerate(digits)]
    if len(tokens) <= _MAX_PREFILTER_TOKENS:
        hits = " + ".join(f"(CASE WHEN {present(token, str(index))} THEN 1 ELSE 0 END)" for index, token in enumerate(tokens))
        guards.append(f"({hits}) >= 2")
    guard = " AND ".join(guards) or "true"

    mapped = "coalesce(CAST(:synonyms AS jsonb) ->> w, w)"
    return f"""
        SELECT f.id FROM (
            SELECT b.id, t.toks, cardinality(t.toks) AS n,
                   (SELECT count(*) FROM unnest(t.toks) AS w WHERE w = ANY(CAST(:tokens AS text[]))) AS shared,
                   (SELECT count(*) FROM unnest(t.toks) AS w WHERE w ~ '^[{_DIGIT_CHARS}]+$') AS digits
            FROM (
                SELECT m.id, {_normalize('m.prompt')} AS norm
                FROM moments m
                LEFT JOIN categories c ON c.id = m.category_id
                WHERE {bucket} AND m.id <> :id AND (CASE WHEN {guard} THEN true ELSE false END)
                OFFSET 0
            ) b
            CROSS JOIN LATERAL (
                SELECT ARRAY(
                    SELECT DISTINCT {mapped}
                    FROM unnest(string_to_array(b.norm, ' ')) AS w
                    WHERE w <> '' AND {mapped} <> ALL(CAST(:stopwords AS text[]))
                ) AS toks
                OFFSET 0
            ) t
            OFFSET 0
        ) f
        WHERE f.n >= 2 AND f.shared >= 2
          AND f.digits = CAST(:digit_count AS integer)
          AND f.toks @> CAST(:digit_tokens AS text[])
          AND (f.shared = least(f.n, CAST(:token_count AS integer))
               OR CAST(f.shared AS float8) / (f.n + CAST(:token_count AS integer) - f.shared)
                  >= CAST(:threshold AS float8))
    """


async def moment_peers(session: AsyncSession, criteria: MomentCriteria) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"id": criteria.id, "ws": _WHITESPACE}
    conditions = []
    for index, (language, value) in enumerate(criteria.prompt_keys):
        params[f"k{index}_lang"] = language
        same_language = f"{_MOMENT_KEY_LANGUAGE} = CAST(:k{index}_lang AS text)"
        conditions.append(_equals_normalized("m.prompt", f"k{index}", value, params, same_language))
        if language == "hi":
            conditions.append(
                f"(m.prompt_hi IS NOT NULL AND "
                f"{_equals_normalized('m.prompt_hi', f'k{index}', value, params, _nonblank('m.prompt_hi'))})"
            )
    # Separate branches let each lookup use its own plan.
    branches = [f"SELECT m.id FROM moments m WHERE {' OR '.join(conditions)}"]
    if criteria.concept_id:
        params["concept_id"] = criteria.concept_id
        branches.append("SELECT m.id FROM moments m WHERE m.content_concept_id = :concept_id")
    if len(criteria.tokens) >= 2:
        branches.append(_wording_candidates(criteria, params))
    return await ed.rows(
        session,
        f"""
        WITH peers AS MATERIALIZED ({' UNION '.join(branches)})
        SELECT {_MOMENT_PEER_COLUMNS}
        FROM peers
        JOIN moments m ON m.id = peers.id
        LEFT JOIN categories c ON c.id = m.category_id
        WHERE m.id <> :id
        ORDER BY m.created_at DESC
        """,
        params,
    )


async def item_peers(session: AsyncSession, criteria: ItemCriteria) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "id": criteria.id,
        "ws": _WHITESPACE,
        "item_type": criteria.item_type,
        "siblings": list(criteria.sibling_ids),
    }
    same_type = ["i.id = ANY(CAST(:siblings AS text[]))"]
    if criteria.answer_key is not None:
        text = _item_text()
        same_type.append(_equals_normalized(text, "answer_key", criteria.answer_key, params, _nonblank(text)))
    type_match = "i.type = :item_type" if criteria.item_type else "coalesce(i.type, '') = :item_type"
    branches = [f"SELECT i.id FROM content_items i WHERE {type_match} AND ({' OR '.join(same_type)})"]
    if criteria.concept_id:
        params["concept_id"] = criteria.concept_id
        branches.append("SELECT i.id FROM content_items i WHERE i.content_concept_id = :concept_id")
    return await ed.rows(
        session,
        f"""
        WITH peers AS MATERIALIZED ({' UNION '.join(branches)})
        SELECT {_ITEM_PEER_COLUMNS}
        FROM peers
        JOIN content_items i ON i.id = peers.id
        WHERE i.id <> :id AND {_item_window()}
        ORDER BY i.updated_at DESC
        """,
        params,
    )


async def moments_with_concept(session: AsyncSession, concept_id: str) -> list[dict[str, Any]]:
    return await ed.rows(
        session,
        f"""
        SELECT {_MOMENT_PEER_COLUMNS}
        FROM moments m
        LEFT JOIN categories c ON c.id = m.category_id
        WHERE m.content_concept_id = :concept_id
        ORDER BY m.created_at DESC
        """,
        {"concept_id": concept_id},
    )


async def items_with_concept(session: AsyncSession, concept_id: str) -> list[dict[str, Any]]:
    return await ed.rows(
        session,
        f"""
        SELECT {_ITEM_PEER_COLUMNS}
        FROM content_items i
        WHERE i.content_concept_id = :concept_id AND {_item_window()}
        ORDER BY i.updated_at DESC
        """,
        {"concept_id": concept_id},
    )


def _moment_peer(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "moment",
        "id": str(row["id"]),
        "prompt": row.get("prompt"),
        "promptHi": row.get("prompt_hi"),
        "language": row.get("content_lang") or "en",
        "category": row.get("category_slug"),
        "conceptId": row.get("content_concept_id"),
        "createdAt": ed.iso(row.get("created_at")),
    }


def _item_peer(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "item",
        "id": str(row["id"]),
        "type": row.get("type"),
        "language": ed.item_language(row.get("locale")),
        "prompt": ed.item_prompt(row),
        "answer": row.get("answer"),
        "conceptId": row.get("content_concept_id"),
        "createdAt": ed.iso(row.get("created_at")),
    }


def _in_library_order(
    entry: dict[str, Any],
    stamp: datetime | None,
    peers: list[dict[str, Any]],
    column: str,
    build: Callable[[dict[str, Any]], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Place the entry among its peers in the order the full library uses."""
    ordered = [build(peer) for peer in peers]
    position = len(peers)
    stamp = ed.aware(stamp)
    if stamp is not None:
        for index, peer in enumerate(peers):
            other = ed.aware(peer.get(column))
            if other is not None and other <= stamp:
                position = index
                break
    ordered.insert(position, entry)
    return ordered


def parse_moment_id(content_id: str) -> UUID | None:
    """Only the canonical id string identifies a moment, as in the library listing."""
    try:
        parsed = UUID(content_id)
    except ValueError:
        return None
    return parsed if str(parsed) == content_id else None


async def load_entry(session: AsyncSession, kind: str, content_id: str) -> dict[str, Any] | None:
    """Build one annotated library entry, or None when it does not exist."""
    now = ed.utcnow()
    if kind == "moment":
        moment_id = parse_moment_id(content_id)
        if moment_id is None:
            return None
        found = await ed.rows(session, ed.MOMENT_SELECT + " WHERE m.id = :id", {"id": moment_id})
        if not found:
            return None
        row = found[0]
        options = await ed.load_options(session, [moment_id])
        tags = await ed.load_tags(session, [moment_id])
        engagement = await ed.engagement_by_moment(session, moment_id=moment_id)
        entry = ed.serialize_moment(
            row,
            options=options.get(content_id, []),
            tags=tags.get(content_id, []),
            now=now,
            engagement=engagement.get(content_id),
        )
        criteria = moment_criteria(row)
        peers = await moment_peers(session, criteria)
        group = _in_library_order(entry, row.get("created_at"), peers, "created_at", _moment_peer)
        if criteria.concept_id:
            group += [_item_peer(peer) for peer in await items_with_concept(session, criteria.concept_id)]
    elif kind == "item":
        if "\x00" in content_id:
            return None
        found = await ed.rows(session, ed.ITEM_SELECT + " WHERE id = :id", {"id": content_id})
        if not found:
            return None
        row = found[0]
        entry = ed.serialize_item(row, now)
        await ed.mark_invalidated_items(session, [entry])
        item = item_criteria(row)
        group = []
        if item.concept_id:
            group = [_moment_peer(peer) for peer in await moments_with_concept(session, item.concept_id)]
        peers = await item_peers(session, item)
        group += _in_library_order(entry, row.get("updated_at"), peers, "updated_at", _item_peer)
    else:
        return None
    freshness.annotate_library(group, now=now, only=(kind, content_id))
    return entry

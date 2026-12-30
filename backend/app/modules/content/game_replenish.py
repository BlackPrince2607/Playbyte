"""Inventory-driven mini-game replenishment: planning, gates, and run claiming."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import GenerationRun
from app.modules.content.duplicates import token_similarity
from app.modules.content.game_policy import LOCALES, policy_for
from app.modules.content.lifecycle import normalize_text
from app.modules.content.quality import evaluate_game_item
from app.modules.content.reference_packs import REQUIRED_PACKS
from app.modules.content.topics import PUBLICATION_LOCK_KEY
from app.modules.content.validation import ContentValidationError, validate_item
from app.modules.content.verification import (
    game_item_deliverable,
    publication_block,
    repair_evidence_excerpts,
    verify_game_item,
)

GAME_LOCK_KEY = PUBLICATION_LOCK_KEY + 2
RUN_PREFIX = "game:"
CHECK_CATEGORY = "game:inventory-check"

# Formats whose answers can be independently checked before publication.
AI_PACKS = frozenset(
    {
        "flag",
        "indian_state",
        "food",
        "landmark",
        "cricketer",
        "footballer",
        "myth_figure",
        "emoji_movie",
        "emoji_phrase",
        "emoji_word",
        "emoji_song",
        "emoji_cricket",
        "emoji_football",
        "emoji_mythology",
        "choice_pair",
    }
)
# Reviewed restore only. A model cannot safely create scene art, false statements, or word groups.
RESTORE_ONLY_PACKS = frozenset({"fact", "word_group", "spot_pair"})
FACTUAL_AI_PACKS = frozenset({"flag", "indian_state", "food", "landmark", "cricketer", "footballer", "myth_figure"})
EMOJI_PACKS = frozenset(
    {
        "emoji_movie",
        "emoji_phrase",
        "emoji_word",
        "emoji_song",
        "emoji_cricket",
        "emoji_football",
        "emoji_mythology",
    }
)

ARCADE_GAMES = (
    "higher_or_lower",
    "memory_sequence",
    "traffic_light",
    "timer_stop",
    "color_match",
    "frenzy_tap",
    "perfect_circle",
    "bubble_burst",
    "lane_dash",
    "triple_match",
    "find_pair",
    "tap_rush",
    "tap_moles",
    "tap_reaction",
    "tap_dont_tap",
    "fruit_frenzy",
    "balloon_pop",
    "maze_runner",
    "connect_dots",
    "arrow_rush",
    "math_rush",
)

PACK_SCHEMAS: dict[str, dict[str, Any]] = {
    "flag": {"family": "factual", "requires": ["answer", "flag emoji", "hints", "retrieved evidence"]},
    "indian_state": {"family": "factual", "requires": ["answer", "emoji or hints", "retrieved evidence"]},
    "food": {"family": "factual", "requires": ["answer", "emoji clue", "hints", "retrieved evidence"]},
    "landmark": {"family": "factual", "requires": ["answer", "emoji clue", "hints", "retrieved evidence"]},
    "cricketer": {"family": "factual", "requires": ["answer", "hints", "retrieved evidence"]},
    "footballer": {"family": "factual", "requires": ["answer", "hints", "retrieved evidence"]},
    "myth_figure": {"family": "factual", "requires": ["answer", "hints", "retrieved evidence"]},
    "emoji_movie": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "emoji_phrase": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "emoji_word": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "emoji_song": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "emoji_cricket": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "emoji_football": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "emoji_mythology": {"family": "emoji", "requires": ["answer", "emoji clue", "hints"]},
    "choice_pair": {"family": "choice", "requires": ["prompt", "two distinct labels"]},
    "fact": {"family": "reviewed", "requires": ["reviewed true/false statements"]},
    "word_group": {"family": "reviewed", "requires": ["reviewed members"]},
    "spot_pair": {"family": "reviewed", "requires": ["reviewed scene pair and differences"]},
}

_FLAG_NAMES = {
    "IN": ("india", "bharat"),
    "PK": ("pakistan",),
    "BD": ("bangladesh",),
    "LK": ("sri lanka",),
    "NP": ("nepal",),
    "BT": ("bhutan",),
    "AF": ("afghanistan",),
    "MV": ("maldives",),
    "US": ("united states", "usa", "america"),
    "GB": ("united kingdom", "uk", "britain"),
    "FR": ("france",),
    "DE": ("germany",),
    "IT": ("italy",),
    "ES": ("spain",),
    "PT": ("portugal",),
    "NL": ("netherlands", "holland"),
    "BE": ("belgium",),
    "CH": ("switzerland",),
    "AT": ("austria",),
    "SE": ("sweden",),
    "NO": ("norway",),
    "DK": ("denmark",),
    "FI": ("finland",),
    "IE": ("ireland",),
    "PL": ("poland",),
    "GR": ("greece",),
    "TR": ("turkey", "turkiye"),
    "RU": ("russia",),
    "UA": ("ukraine",),
    "CN": ("china",),
    "JP": ("japan",),
    "KR": ("south korea", "korea"),
    "AU": ("australia",),
    "NZ": ("new zealand",),
    "CA": ("canada",),
    "MX": ("mexico",),
    "BR": ("brazil",),
    "AR": ("argentina",),
    "ZA": ("south africa",),
    "EG": ("egypt",),
    "NG": ("nigeria",),
    "KE": ("kenya",),
    "SA": ("saudi arabia",),
    "AE": ("united arab emirates", "uae"),
    "SG": ("singapore",),
    "MY": ("malaysia",),
    "ID": ("indonesia",),
    "TH": ("thailand",),
    "VN": ("vietnam",),
    "PH": ("philippines",),
}


def concept_key(item_id: str) -> str:
    return item_id[:-3] if item_id.endswith(".hi") else item_id


def generated_id(pack_id: str, concept: str, locale: str) -> str:
    digest = hashlib.sha1(f"{pack_id}:{normalize_text(concept)}".encode()).hexdigest()[:12]
    base = f"{pack_id}.gen.{digest}"
    return f"{base}.hi" if locale.lower().startswith("hi") else base


def generation_mode(pack_id: str) -> str:
    if pack_id in AI_PACKS:
        return "ai"
    if pack_id in RESTORE_ONLY_PACKS:
        return "reviewed_restore"
    return "unsupported"


def shortfall(available: int, policy: dict[str, int]) -> int:
    if available >= policy["target"]:
        return 0
    room = max(0, policy["max"] - available)
    return max(0, min(policy["target"] - available, room))


def batch_counts(needed: int, batch_size: int) -> list[int]:
    remaining = max(0, needed)
    batches: list[int] = []
    while remaining > 0:
        take = min(batch_size, remaining)
        batches.append(take)
        remaining -= take
    return batches


def inventory_health(available: int, minimum: int, *, generation_failed: bool = False) -> str:
    if generation_failed and available < minimum:
        return "generation_failed"
    if available <= 0:
        return "critical"
    if available < minimum:
        return "low"
    return "healthy"


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def select_replenishment_jobs(
    report: dict[str, Any],
    runs: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Choose AI jobs. Healthy inventory, cooldown, and in-flight runs produce no model work."""
    now = now or datetime.now(UTC)
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        category = str(run.get("category") or "")
        if not category.startswith(RUN_PREFIX) or category == CHECK_CATEGORY:
            continue
        pack_id = category[len(RUN_PREFIX) :]
        locale = str(run.get("language") or "")
        key = (pack_id, locale)
        previous = latest.get(key)
        started = _aware(run.get("started_at") if isinstance(run.get("started_at"), datetime) else None)
        if previous is None or (started and previous.get("_started") and started > previous["_started"]) or (
            started and not previous.get("_started")
        ):
            latest[key] = {**run, "_started": started}

    jobs: list[dict[str, Any]] = []
    packs = report.get("packs") if isinstance(report.get("packs"), dict) else {}
    for pack_id in REQUIRED_PACKS:
        if generation_mode(pack_id) != "ai":
            continue
        locales = packs.get(pack_id, {}).get("locales", {}) if isinstance(packs.get(pack_id), dict) else {}
        for locale in LOCALES:
            policy = policy_for(pack_id, locale)
            locale_report = locales.get(locale) if isinstance(locales.get(locale), dict) else {}
            available = int(locale_report.get("available", locale_report.get("deliverable", 0)) or 0)
            needed = shortfall(available, policy)
            if needed <= 0:
                continue
            last = latest.get((pack_id, locale))
            if last:
                started = last.get("_started")
                status = str(last.get("status") or "")
                if status == "running" and started and now - started < timedelta(hours=1):
                    continue
                cooldown = timedelta(hours=policy["cooldownHours"])
                # Empty packs recover immediately. Cooldown still applies once stock exists.
                if available > 0 and started and now - started < cooldown:
                    continue
            jobs.append(
                {
                    "packId": pack_id,
                    "locale": locale,
                    "available": available,
                    "needed": needed,
                    "batchSize": policy["batchSize"],
                    "batches": batch_counts(needed, policy["batchSize"]),
                    "policy": policy,
                    "reason": "below-target" if available >= policy["min"] else "below-minimum",
                }
            )
    return jobs


def _emoji(item: dict[str, Any]) -> str:
    for media in item.get("media") or []:
        if isinstance(media, dict) and media.get("kind") == "emoji":
            return str(media.get("value") or "").strip()
    return ""


def flag_iso(emoji: str) -> str | None:
    letters = [chr(ord(char) - 0x1F1E6 + ord("A")) for char in emoji if 0x1F1E6 <= ord(char) <= 0x1F1FF]
    if len(letters) != 2:
        return None
    return "".join(letters)


def _answer_blob(item: dict[str, Any]) -> str:
    if item.get("type") == "choice_pair":
        attributes = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
        left = attributes.get("a") if isinstance(attributes.get("a"), dict) else {}
        right = attributes.get("b") if isinstance(attributes.get("b"), dict) else {}
        return f"{attributes.get('prompt') or ''} {left.get('label') or ''} {right.get('label') or ''}"
    hints = " ".join(str(hint) for hint in item.get("hints") or [])
    return f"{item.get('answer') or ''} {hints}"


def duplicate_game_reason(item: dict[str, Any], peers: list[dict[str, Any]]) -> str | None:
    item_id = str(item.get("id") or "")
    locale = str(item.get("locale") or "")
    concept = concept_key(item_id)
    answer = normalize_text(str(item.get("answer") or ""))
    emoji = _emoji(item)
    blob = _answer_blob(item)
    for peer in peers:
        if str(peer.get("id") or "") == item_id:
            return "duplicate-id"
        peer_locale = str(peer.get("locale") or "")
        peer_concept = concept_key(str(peer.get("id") or ""))
        if peer_locale == locale and peer_concept == concept:
            return "concept-duplicate"
        if peer_locale != locale and peer_concept == concept:
            continue
        if peer_locale != locale:
            # A shared concept is the bilingual twin. A different concept with the same
            # normalized answer in the other language is still the same question.
            if answer and normalize_text(str(peer.get("answer") or "")) == answer and concept != peer_concept:
                return "cross-language-duplicate"
            continue
        if answer and normalize_text(str(peer.get("answer") or "")) == answer:
            return "duplicate-answer"
        if emoji and _emoji(peer) == emoji:
            return "duplicate-clue"
        if blob and token_similarity(blob, _answer_blob(peer)) >= 0.86:
            return "semantic-duplicate"
    return None


def format_issues(item: dict[str, Any]) -> list[str]:
    pack_id = str(item.get("type") or "")
    issues: list[str] = []
    answer = str(item.get("answer") or "").strip()
    hints = [str(hint) for hint in item.get("hints") or []]
    if pack_id in EMOJI_PACKS or pack_id in FACTUAL_AI_PACKS:
        if not answer:
            issues.append("missing-answer")
        if len(hints) < 1:
            issues.append("missing-hints")
        if answer and any(normalize_text(answer) == normalize_text(hint) for hint in hints):
            issues.append("hint-reveals-answer")
        if pack_id.startswith("emoji") or pack_id in {"flag", "food", "landmark"}:
            if not _emoji(item):
                issues.append("missing-emoji-clue")
    if pack_id == "flag":
        iso = flag_iso(_emoji(item))
        if iso is None:
            issues.append("invalid-flag-emoji")
        elif not str(item.get("locale") or "").lower().startswith("hi"):
            names = _FLAG_NAMES.get(iso)
            accepted = {normalize_text(answer), *(normalize_text(str(alias)) for alias in item.get("aliases") or [])}
            if not names or not (accepted & set(names)):
                issues.append("flag-answer-mismatch")
    if pack_id in FACTUAL_AI_PACKS:
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        evidence = source.get("evidence") if isinstance(source.get("evidence"), list) else item.get("evidence")
        if not evidence:
            issues.append("missing-evidence")
    if pack_id == "choice_pair":
        attributes = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
        prompt = str(attributes.get("prompt") or "").strip()
        left = attributes.get("a") if isinstance(attributes.get("a"), dict) else {}
        right = attributes.get("b") if isinstance(attributes.get("b"), dict) else {}
        if len(prompt) < 8:
            issues.append("weak-choice-prompt")
        if not str(left.get("label") or "").strip() or not str(right.get("label") or "").strip():
            issues.append("missing-choice-labels")
    return issues


def gate_game_candidate(
    raw: dict[str, Any],
    peers: list[dict[str, Any]],
    *,
    fetch: Callable[[str], str | None] | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return an approved candidate or rejection reasons. Never lowers quality gates."""
    reasons: list[str] = []
    try:
        item = validate_item(raw)
    except ContentValidationError as exc:
        return None, [str(exc)]
    reasons.extend(evaluate_game_item(item))
    reasons.extend(format_issues(item))
    duplicate = duplicate_game_reason(item, peers)
    if duplicate:
        reasons.append(duplicate)
    source = dict(item.get("source") or {})
    if raw.get("evidence") and "evidence" not in source:
        source["evidence"] = raw.get("evidence")
        item["source"] = source
    evidence = source.get("evidence") if isinstance(source.get("evidence"), list) else item.get("evidence")
    repaired = repair_evidence_excerpts(
        evidence if isinstance(evidence, list) else None,
        str(item.get("answer") or ""),
        accepted_answers=[str(alias).strip() for alias in item.get("aliases") or [] if str(alias).strip()],
        fetch=fetch,
    )
    if isinstance(repaired, list):
        source["evidence"] = repaired
        item["source"] = source
        item["evidence"] = repaired
    decision = verify_game_item(item, peers=peers, fetch=fetch)
    blocked = publication_block(decision)
    if blocked:
        reasons.append(blocked)
    if reasons:
        return None, list(dict.fromkeys(reasons))
    if not game_item_deliverable({**item, "source": {**source, "verification": decision.to_dict()}}, peers=[*peers, item]):
        # Delivery re-check uses stored retrieved evidence when a live fetch is unavailable.
        stored = {**item, "source": {**source, "verification": decision.to_dict()}, "status": "approved"}
        if decision.method != "retrieved-source-evidence" and not game_item_deliverable(stored, peers=[*peers, item]):
            return None, ["unplayable"]
    item["status"] = "approved"
    item["contentConceptId"] = f"game:{item['type']}:{concept_key(item['id'])}"
    return item, []


def prepare_generated_item(pack_id: str, locale: str, raw: dict[str, Any]) -> dict[str, Any]:
    concept = str(raw.get("conceptKey") or raw.get("answer") or raw.get("id") or "").strip()
    item = dict(raw)
    item["id"] = generated_id(pack_id, concept or "item", locale)
    item["type"] = pack_id
    item["locale"] = locale
    item["status"] = "approved"
    item.setdefault("schemaVersion", 1)
    item.setdefault("categories", [])
    item.setdefault("tags", ["generated"])
    item.setdefault("difficulty", 0.5)
    item.setdefault("popularity", 0.5)
    item.setdefault("aliases", [])
    item.setdefault("hints", [])
    item.setdefault("media", [])
    item.setdefault("facts", [])
    item.setdefault("attributes", {})
    source = dict(item.get("source") or {})
    source.setdefault("kind", "generated")
    source.setdefault("ref", "game-replenishment")
    if item.get("evidence") and "evidence" not in source:
        source["evidence"] = item.get("evidence")
    item["source"] = source
    return item


def limit_jobs(jobs: list[dict[str, Any]], runs: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Keep the most urgent jobs, serving the longest-waiting packs first."""
    latest: dict[tuple[str, str], float] = {}
    for run in runs:
        started = _aware(run.get("started_at"))
        key = (str(run.get("category") or ""), str(run.get("language") or ""))
        if started:
            latest[key] = max(latest.get(key, 0.0), started.timestamp())
    ordered = sorted(jobs, key=lambda job: (job.get("reason") != "below-minimum",
                                            latest.get((f"{RUN_PREFIX}{job['packId']}", job["locale"]), 0.0)))
    return ordered[: max(0, limit)]


async def claim_game_replenishment(session: AsyncSession, report: dict[str, Any]) -> dict[str, Any]:
    from app.modules.runtime_config.store import current_config, refresh_runtime_config

    await refresh_runtime_config(session)
    cfg = current_config()
    if not cfg["flags"]["generationEnabled"] or not cfg["games"]["replenishBelowTarget"]:
        return {"jobs": [], "generationDisabled": True}
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": GAME_LOCK_KEY})
    rows = list(
        await session.scalars(
            select(GenerationRun)
            .where(GenerationRun.category.like("game:%"))
            .order_by(GenerationRun.started_at.desc())
            .limit(2000)
        )
    )
    runs = [
        {
            "category": row.category,
            "language": row.language,
            "status": row.status,
            "started_at": row.started_at,
        }
        for row in rows
    ]
    planned = select_replenishment_jobs(report, runs)
    from app.modules.content.budget import DEFAULT_BUDGET, PIPELINE

    budget = {**DEFAULT_BUDGET, **(cfg.get("generationBudget") or {})}
    if budget.get("pipeline") == PIPELINE:
        planned = limit_jobs(planned, runs, int(budget["gameJobsPerRun"]))
    jobs = []
    for job in planned:
        run = GenerationRun(
            status="running",
            category=f"{RUN_PREFIX}{job['packId']}",
            language=job["locale"],
            trigger_reason=job["reason"],
            candidates=job["needed"],
            model_calls=0,
            notes=f"available={job['available']} needed={job['needed']}",
        )
        session.add(run)
        await session.flush()
        jobs.append({**job, "runId": str(run.id)})
    check = GenerationRun(
        status="published",
        category=CHECK_CATEGORY,
        language="all",
        trigger_reason="inventory-check",
        candidates=0,
        published=0,
        rejected=0,
        notes=datetime.now(UTC).isoformat(),
        finished_at=datetime.now(UTC),
    )
    session.add(check)
    await session.flush()
    return {"jobs": jobs, "checkedAt": check.notes, "arcadeSkipped": list(ARCADE_GAMES), "budget": budget}

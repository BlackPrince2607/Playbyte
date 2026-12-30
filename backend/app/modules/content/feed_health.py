"""Feed health metrics and the context the grounded pipeline reads before a run."""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.postgres.models import GenerationRun, Moment, MomentView
from app.modules.content.duplicates import cached_tokens
from app.modules.content.grounded_plan import decode_metrics, was_deferred
from app.modules.content.lifecycle import aware, normalize_text
from app.modules.content.media import image_requirement, media_entries, stored_media

PUZZLE_CATEGORIES = {"maths", "math-puzzles", "word-puzzles"}


def card_kind(card: dict[str, Any]) -> str:
    if card.get("category") in PUZZLE_CATEGORIES or card.get("category") == "memory-games":
        return "puzzle"
    if card.get("scoringMode") == "correct_option":
        return "quiz"
    return "this_or_that" if card.get("contentFormat") == "this_or_that" else "poll"


def duplicate_count(cards: list[dict[str, Any]], threshold: float = 0.55) -> int:
    """Cards that repeat an earlier card in the same language."""
    seen: dict[str, list[tuple[str, frozenset[str]]]] = defaultdict(list)
    duplicates = 0
    for card in cards:
        prompt = str(card.get("prompt") or "")
        norm, toks = normalize_text(prompt), cached_tokens(prompt)
        bucket = seen[card.get("language") or "en"]
        if any(norm == other or (toks and otoks and len(toks & otoks) / len(toks | otoks) >= threshold) for other, otoks in bucket):
            duplicates += 1
        bucket.append((norm, toks))
    return duplicates


def has_evidence(verification: dict[str, Any]) -> bool:
    """A verified status counts only with a cited source and excerpt behind it."""
    if verification.get("status") != "verified":
        return False
    return any(isinstance(e, dict) and e.get("source") and e.get("excerpt")
               and e.get("source") != "deterministic:invented" for e in verification.get("evidence") or [])


def _ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def summarize_cards(cards: list[dict[str, Any]], *, now: datetime | None = None,
                    broken: set[str] | None = None) -> dict[str, Any]:
    """Pure summary over card dicts, shared by the API and offline reports."""
    now = now or datetime.now(UTC)
    by_category: Counter[str] = Counter()
    by_language: Counter[str] = Counter()
    by_kind: Counter[str] = Counter()
    coverage: dict[str, Counter[str]] = defaultdict(Counter)
    total_cov: Counter[str] = Counter()
    quizzes = evidenced = fresh = unseen = 0
    ages: list[float] = []
    image_keys: list[str] = []
    for card in cards:
        category, language = card.get("category") or "unknown", card.get("language") or "en"
        kind = card_kind(card)
        by_category[category] += 1
        by_language[language] += 1
        by_kind[kind] += 1
        details = card.get("details") if isinstance(card.get("details"), dict) else {}
        if card.get("scoringMode") == "correct_option":
            quizzes += 1
            verification = details.get("verification") if isinstance(details.get("verification"), dict) else {}
            if has_evidence(verification):
                evidenced += 1
        started = aware(card.get("startsAt"))
        if started:
            age = (now - started).total_seconds() / 3600
            ages.append(age)
            fresh += age <= 24
        unseen += 0 if card.get("seen") else 1
        media = stored_media(details)
        requirement = media.get("requirement") or image_requirement(category, card.get("contentFormat"), card.get("contentType"))
        eligible = bool(media["eligible"]) if "eligible" in media else requirement != "none"
        keys = [key for key in card.get("imageKeys") or [] if key]
        image_keys.extend(keys)
        for bucket in (total_cov, coverage[f"category:{category}"], coverage[f"language:{language}"]):
            bucket["cards"] += 1
            bucket["withImage"] += bool(keys)
            if eligible:
                bucket["eligible"] += 1
                bucket["covered"] += bool(keys)
                bucket["fallback"] += (not keys) and media.get("status") == "fallback"
            if requirement == "required":
                bucket["required"] += 1
                bucket["requiredMissing"] += not keys

    def cov(bucket: Counter[str]) -> dict[str, Any]:
        return {**{k: bucket[k] for k in ("cards", "withImage", "eligible", "covered", "fallback", "required", "requiredMissing")},
                "coverage": _ratio(bucket["covered"], bucket["eligible"])}

    ages.sort()
    unique_keys = set(image_keys)
    return {
        "cards": len(cards),
        "byCategory": dict(sorted(by_category.items())),
        "byLanguage": dict(sorted(by_language.items())),
        "byKind": dict(sorted(by_kind.items())),
        "duplicateRate": _ratio(duplicate_count(cards), len(cards)),
        "evidenceBackedRate": _ratio(evidenced, quizzes),
        "evidenceBacked": evidenced,
        "scoredCards": quizzes,
        "fresh24h": fresh,
        "medianAgeHours": round(ages[len(ages) // 2], 1) if ages else None,
        "unseen": unseen,
        "images": {
            **cov(total_cov),
            "byCategory": {k.split(":", 1)[1]: cov(v) for k, v in sorted(coverage.items()) if k.startswith("category:")},
            "byLanguage": {k.split(":", 1)[1]: cov(v) for k, v in sorted(coverage.items()) if k.startswith("language:")},
            "uniqueImages": len(unique_keys),
            "broken": len(unique_keys & broken) if broken is not None else None,
            "brokenRate": _ratio(len(unique_keys & broken), len(unique_keys)) if broken is not None else None,
        },
    }


def summarize_runs(runs: list[Any]) -> dict[str, Any]:
    totals: Counter[str] = Counter()
    image_totals: Counter[str] = Counter()
    cost = 0.0
    statuses: Counter[str] = Counter()
    for run in runs:
        if str(run.category or "").startswith("game:"):
            continue
        if was_deferred(run):
            statuses["deferred"] += 1
            continue
        statuses[run.status] += 1
        metrics = decode_metrics(run.notes)
        totals["candidates"] += int(run.candidates or 0)
        totals["published"] += int(run.published or 0)
        totals["modelCalls"] += int(run.model_calls or 0)
        cost += float(run.estimated_cost_usd or 0)
        for name, value in (metrics.get("counts") or {}).items():
            if isinstance(value, int):
                totals[f"m.{name}"] += value
        for name, value in (metrics.get("images") or {}).items():
            if isinstance(value, int):
                image_totals[name] += value
        totals["tokens"] += int(metrics.get("tokens") or 0)
    return {
        "runsByStatus": dict(statuses),
        "candidates": totals["candidates"],
        "published": totals["published"],
        "publicationYield": _ratio(totals["published"], totals["candidates"]),
        "modelCalls": totals["modelCalls"],
        "tokens": totals["tokens"],
        "costUsd": round(cost, 4),
        "costPerPublishedCard": round(cost / totals["published"], 5) if totals["published"] else None,
        "pipelineCounts": {k[2:]: v for k, v in totals.items() if k.startswith("m.")},
        "imageProcessing": dict(image_totals),
    }


def _card(moment: Moment, seen: set) -> dict[str, Any]:
    return {
        "category": moment.category.slug if moment.category else None,
        "language": moment.content_lang or "en",
        "prompt": moment.prompt,
        "scoringMode": moment.scoring_mode,
        "contentFormat": moment.content_format,
        "contentType": moment.content_type,
        "details": moment.quality_details,
        "startsAt": moment.starts_at or moment.created_at,
        "seen": moment.id in seen,
        "imageKeys": [moment.prompt_image_key, *(o.image_key for o in moment.options)],
    }


async def _broken_images(keys: set[str]) -> set[str]:
    import httpx

    from app.modules.feed.service import media_url

    gate = asyncio.Semaphore(8)
    broken: set[str] = set()
    async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
        async def check(key: str) -> None:
            url = media_url(key)
            if not url:
                broken.add(key)
                return
            async with gate:
                try:
                    response = await client.get(url, headers={"Range": "bytes=0-63"})
                    if response.status_code >= 400 or not response.headers.get("content-type", "").startswith("image/"):
                        broken.add(key)
                except httpx.HTTPError:
                    broken.add(key)

        await asyncio.gather(*(check(key) for key in sorted(keys)[:200]))
    return broken


async def feed_health_report(session: AsyncSession, *, check_images: bool = False) -> dict[str, Any]:
    from app.modules.content.inventory import feed_can_show

    now = datetime.now(UTC)
    moments = list(await session.scalars(
        select(Moment).options(selectinload(Moment.options), selectinload(Moment.category)).where(Moment.status == "live")
    ))
    active = [m for m in moments if m.ends_at is None or aware(m.ends_at) > now]
    deliverable = [m for m in active if feed_can_show(m)]
    ids = [m.id for m in active]
    seen = set(await session.scalars(select(MomentView.moment_id).where(MomentView.moment_id.in_(ids)).distinct())) if ids else set()
    cards = [_card(m, seen) for m in deliverable]
    broken = await _broken_images({k for c in cards for k in c["imageKeys"] if k}) if check_images else None
    runs = list(await session.scalars(
        select(GenerationRun).where(GenerationRun.category.is_not(None), GenerationRun.started_at >= now - timedelta(days=7))
        .order_by(GenerationRun.started_at.desc())
    ))
    last = next((r for r in runs if not str(r.category).startswith("game:")), None)
    game_items = await session.scalar(text("SELECT count(*) FROM content_items WHERE status = 'approved'"))
    return {
        "generatedAt": now.isoformat(),
        "liveUnexpired": len(active),
        "hiddenByVerification": len(active) - len(deliverable),
        "feed": summarize_cards(cards, now=now, broken=broken),
        "approvedGameItems": int(game_items or 0),
        "generation7d": summarize_runs(runs),
        "lastGenerationAt": aware(last.started_at).isoformat() if last else None,
        "hoursSinceLastGeneration": round((now - aware(last.started_at)).total_seconds() / 3600, 1) if last else None,
    }


async def pipeline_context(session: AsyncSession) -> dict[str, Any]:
    from app.modules.content.budget import PIPELINE

    now = datetime.now(UTC)
    rows = await session.execute(text(
        """
        SELECT m.id, c.slug, m.content_lang, m.status, m.created_at, m.ends_at, m.quality_details
        FROM moments m JOIN categories c ON c.id = m.category_id
        WHERE m.created_at >= :since AND m.quality_details ->> 'pipeline' = :pipeline
        ORDER BY m.created_at DESC LIMIT 3000
        """
    ), {"since": now - timedelta(days=60), "pipeline": PIPELINE})
    subjects: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    expired: list[str] = []
    for mid, slug, language, status, created, ends, details in rows:
        details = details if isinstance(details, dict) else {}
        over = ends is not None and aware(ends) <= now
        if over and status in {"live", "closed"}:
            expired.append(str(mid))
        if details.get("subject"):
            subjects.append({"category": slug, "language": language, "subject": details["subject"],
                             "createdAt": aware(created).isoformat()})
        if status in {"live", "ready", "draft", "scheduled"} and not over:
            for entry in media_entries(details):
                images.append({"language": language, "category": slug, "key": entry.get("key"),
                               "subjectId": entry.get("subjectId"), "sha256": entry.get("sha256"),
                               "phash": entry.get("phash"), "meta": entry})
    drafts = list(await session.scalars(
        select(Moment).options(selectinload(Moment.options), selectinload(Moment.category))
        .where(Moment.status.in_(("draft", "ready")), Moment.generation_batch_id.is_not(None),
               Moment.created_at >= now - timedelta(hours=48))
        .order_by(Moment.created_at.desc()).limit(100)
    ))
    recoverable = []
    for m in drafts:
        details = m.quality_details if isinstance(m.quality_details, dict) else {}
        if details.get("pipeline") != PIPELINE or (m.ends_at and aware(m.ends_at) <= now):
            continue
        verification = details.get("verification") if isinstance(details.get("verification"), dict) else {}
        if m.scoring_mode == "correct_option" and not has_evidence(verification):
            continue
        recoverable.append({"id": str(m.id), "status": m.status, "prompt": m.prompt,
                            "categorySlug": m.category.slug if m.category else None, "contentLang": m.content_lang,
                            "scoringMode": m.scoring_mode, "generationBatchId": str(m.generation_batch_id)})
    return {"subjects": subjects, "images": images, "recoverable": recoverable, "expired": expired}

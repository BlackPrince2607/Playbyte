"""Publication gates: topic validity, quality, sources, and duplicate history."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import AppError
from app.infrastructure.postgres.models import Category, ContentTopic
from app.modules.content.duplicates import (
    duplicate_reason,
    factual_source_issue,
    quality_score,
    shared_concept,
)
from app.modules.content.lifecycle import CONTENT_CLASSES, classify_content, topic_can_produce_cards
from app.modules.content.publication_history import get_publication_context
from app.modules.content.topics import (
    acquire_publication_lock,
    record_rejection,
    stored_policy,
    upsert_topic,
)


def _labels(options: list[Any]) -> list[str]:
    labels: list[str] = []
    for opt in options:
        if isinstance(opt, str):
            labels.append(opt)
        elif isinstance(opt, dict):
            labels.append(str(opt.get("label") or ""))
    return labels


async def prepare_publication(session: AsyncSession, body: Any) -> dict[str, Any]:
    generated = body.generationBatchId is not None or bool(body.conceptKey or body.contentConceptId or body.topicKey)
    concept = body.contentConceptId or (
        shared_concept(body.conceptKey, body.prompt) if body.conceptKey else None
    )
    cat = await session.get(Category, body.categoryId)
    if cat is None:
        raise AppError("invalid", "Unknown category.", 422)
    category = cat.slug
    if body.categorySlug is not None and body.categorySlug != category:
        raise AppError("invalid", "The category slug does not match the category ID.", 422)
    policy = await stored_policy(session, category)
    options = body.option_payload()
    labels = _labels(options)
    quality = quality_score(body.prompt, labels, model_score=None)
    from app.modules.content.sources import is_reference_source

    content_class = body.contentClass
    if content_class and content_class not in CONTENT_CLASSES:
        raise AppError("invalid", "Unknown content class.", 422)
    # An encyclopedia citation supports a lasting fact. It is not a news trend.
    reference_only = is_reference_source(body.sourceReference)
    trend_source = None if reference_only else body.sourceReference
    if not content_class:
        content_class = classify_content(
            category=category or "",
            has_live_trend=bool(trend_source and str(trend_source).startswith(("http", "rss-"))),
            source_type="rss" if trend_source else "agent",
            is_knowledge=body.scoringMode == "correct_option" or bool(set(body.tags or []) & {"quiz", "trivia"}),
            policy=policy,
        )

    # Serialize topic creation and duplicate checks together. A concurrent submission
    # for the same topic must reuse its row, not race the topic key's unique index.
    await acquire_publication_lock(session)
    topic_id: UUID | None = body.topicId
    topic: ContentTopic | None = None
    if topic_id is not None:
        topic = await session.get(ContentTopic, topic_id)
        if topic is None or topic.category != category:
            raise AppError("invalid", "Unknown topic for this category.", 422)
    elif trend_source and not (body.topicKey or body.topicName):
        topic = await session.scalar(
            select(ContentTopic)
            .where(ContentTopic.category == category, ContentTopic.source_reference == body.sourceReference)
            .order_by(ContentTopic.updated_at.desc())
            .limit(1)
        )
        if topic is not None:
            topic_id = topic.id
    elif body.topicKey or body.topicName:
        topic = await upsert_topic(
            session,
            category=category or "",
            name=body.topicName or body.prompt,
            source_type="rss" if trend_source else "agent",
            source_reference=body.sourceReference,
            content_class=content_class,
            key=body.topicKey,
        )
        if topic.category != category:
            raise AppError("invalid", "Unknown topic for this category.", 422)
        topic_id = topic.id
    if topic is not None and not topic_can_produce_cards(topic.topic_status, topic.expires_at):
        await record_rejection(
            session,
            run_id=body.generationBatchId,
            category=category,
            language=body.contentLang,
            prompt=body.prompt,
            stage="topic",
            reason=f"topic-{topic.topic_status.lower()}",
            payload=body.model_dump(mode="json"),
        )
        raise AppError("topic_inactive", "Expired or invalidated topics cannot create new cards.", 422)

    from app.modules.runtime_config.store import current_config

    publishing = current_config()["publishing"]
    generation = current_config()["generation"]
    language = (body.contentLang or "en").lower()
    if language not in generation["languages"]:
        raise AppError("language_disabled", "This language is not enabled for publishing.", 422)
    if category and category not in generation["categories"]:
        raise AppError("category_disabled", "This category is not enabled for publishing.", 422)

    tags = set(body.tags or [])
    is_quiz = body.scoringMode == "correct_option" or bool(tags & {"quiz", "trivia"})
    if is_quiz and not publishing["allowTrivia"]:
        raise AppError("trivia_disabled", "Trivia publishing is disabled.", 422)
    if not is_quiz and not publishing["allowPolls"]:
        raise AppError("polls_disabled", "Poll publishing is disabled.", 422)
    if category in set(publishing["quizOnlyCategories"]) and not is_quiz:
        raise AppError("quiz_only", "This category accepts quiz content only.", 422)
    if is_quiz and publishing["requireFourTriviaOptions"] and len(options) != 4:
        raise AppError("trivia_options", "Trivia cards require exactly four options.", 422)

    minimum = policy.min_quality if policy else 0.5
    reason = None
    stage = "quality"

    from app.modules.content.quality import Candidate, evaluate_candidate

    option_rows = []
    for opt in options:
        if isinstance(opt, str):
            option_rows.append({"label": opt, "isCorrect": False})
        elif isinstance(opt, dict):
            row = {"label": str(opt.get("label") or ""), "isCorrect": bool(opt.get("isCorrect"))}
            for key in ("aliases", "englishAlias", "answerEn", "englishAnswer"):
                if opt.get(key):
                    row[key] = opt[key]
            option_rows.append(row)
    if concept is None:
        concept = shared_concept(None, body.prompt)
    if quality < minimum:
        # Keep local diagnostics and verification, but do not scan publication history.
        evaluation = evaluate_candidate(
            Candidate(
                prompt=body.prompt,
                options=option_rows,
                category=category or "",
                language=body.contentLang or "en",
                content_format=body.contentFormat,
                content_type=body.contentType,
                scoring_mode=body.scoringMode,
                tags=list(body.tags or []),
                content_class=content_class,
                source_reference=body.sourceReference,
                brief_id=body.briefId,
                concept_id=concept,
                concept_key=body.conceptKey,
                explanation=body.explanation,
                verification_status=body.verificationStatus,
                evidence=getattr(body, "evidence", None),
                self_reported_score=body.qualityScore,
                topic_expired=topic is not None and not topic_can_produce_cards(topic.topic_status, topic.expires_at),
                history=[],
                game_prompts=[],
            )
        )
        from app.modules.content.verification import verify_moment

        verification = verify_moment(
            body.prompt,
            option_rows,
            scoring_mode=body.scoringMode,
            content_format=body.contentFormat,
            content_type=body.contentType,
            tags=list(body.tags or []),
            evidence=getattr(body, "evidence", None),
            explanation=body.explanation,
            claimed_status=body.verificationStatus,
        )
        quality_details = evaluation.to_dict()
        quality_details["verification"] = verification.to_dict()
        quality_details["verificationStatus"] = verification.status
        quality_details["localQualityScore"] = quality
        await record_rejection(
            session,
            run_id=body.generationBatchId,
            category=category,
            language=body.contentLang,
            prompt=body.prompt,
            stage="quality",
            reason=f"quality-below-{minimum}",
            quality_score=quality,
            details=quality_details,
            payload=body.model_dump(mode="json"),
        )
        raise AppError("rejected_candidate", f"Candidate rejected: quality-below-{minimum}.", 422)

    evidence_in = getattr(body, "evidence", None)
    if is_quiz and isinstance(evidence_in, list) and any(
        isinstance(e, dict) and e.get("grounding") == "strict" for e in evidence_in
    ):
        import asyncio

        from app.modules.content.grounding import alias_plausible
        from app.modules.content.sources import wiki_hindi_title
        from app.modules.content.verification import prefetch_evidence

        # Warm the source cache off the event loop.
        await prefetch_evidence(evidence_in)
        for entry in evidence_in[:3]:
            alias = str(entry.get("alias") or "") if isinstance(entry, dict) else ""
            if alias and not any(alias_plausible(label, alias) for label in labels):
                await asyncio.to_thread(wiki_hindi_title, alias)

    publication = await get_publication_context(session)
    history = publication.history
    game_prompts = publication.game_prompts
    evaluation = evaluate_candidate(
        Candidate(
            prompt=body.prompt,
            options=option_rows,
            category=category or "",
            language=body.contentLang or "en",
            content_format=body.contentFormat,
            content_type=body.contentType,
            scoring_mode=body.scoringMode,
            tags=list(body.tags or []),
            content_class=content_class,
            source_reference=body.sourceReference,
            brief_id=body.briefId,
            concept_id=concept,
            concept_key=body.conceptKey,
            explanation=body.explanation,
            verification_status=body.verificationStatus,
            evidence=getattr(body, "evidence", None),
            self_reported_score=body.qualityScore,
            topic_expired=topic is not None and not topic_can_produce_cards(topic.topic_status, topic.expires_at),
            history=history,
            game_prompts=game_prompts,
        )
    )
    quality_details = evaluation.to_dict()
    if reason is None and evaluation.outcome == "rejected":
        reason = evaluation.rejection_reasons[0] if evaluation.rejection_reasons else "quality-below-threshold"
        stage = "quality"
    if reason is None and evaluation.outcome == "review" and not body.qualityReviewApproved:
        await record_rejection(
            session,
            run_id=body.generationBatchId,
            category=category,
            language=body.contentLang,
            prompt=body.prompt,
            stage="human-review",
            reason="human-review:" + ",".join(
                evaluation.rejection_reasons
                or [evaluation.verification_status if evaluation.verification_status not in {"", "not-required"} else "secondary-evaluation"]
            ),
            quality_score=evaluation.overall_score / 100,
            details=quality_details,
            payload=body.model_dump(mode="json"),
            review_status="pending",
        )
        raise AppError("quality_review", "Candidate is held for human review and was not published.", 422)
    if evaluation.outcome == "review" and body.qualityReviewApproved and evaluation.rejection_reasons == ["verification-required"]:
        quality_details["verificationStatus"] = "human-verified"
    elif evaluation.outcome == "review" and body.qualityReviewApproved:
        quality_details["humanReview"] = "approved"
    tags = set(body.tags or [])
    factual = body.scoringMode == "correct_option" or bool(tags & {"quiz", "trivia"})
    if reason is None and factual:
        from app.modules.content.factual import factual_issue

        factual_problem = factual_issue(body.prompt, option_rows, knowledge=True)
        if factual_problem:
            reason = factual_problem
            stage = "factual"
    source_issue = factual_source_issue(
        is_factual=factual,
        content_class=content_class,
        source_reference=body.sourceReference,
        brief_id=body.briefId,
    )
    if reason is None and source_issue:
        reason = source_issue
        stage = "factual"
    from app.modules.content.verification import (
        answer_aliases,
        publication_block,
        repair_evidence_excerpts,
        verify_moment,
    )

    evidence = getattr(body, "evidence", None)
    marked_answer = next((str(opt.get("label") or "") for opt in option_rows if opt.get("isCorrect")), "")
    if factual and evidence and marked_answer:
        evidence = repair_evidence_excerpts(
            evidence,
            marked_answer,
            accepted_answers=answer_aliases(option_rows),
        )
    verification = verify_moment(
        body.prompt,
        option_rows,
        scoring_mode=body.scoringMode,
        content_format=body.contentFormat,
        content_type=body.contentType,
        tags=list(body.tags or []),
        evidence=evidence,
        explanation=body.explanation,
        claimed_status=body.verificationStatus,
    )
    quality_details["verification"] = verification.to_dict()
    quality_details["verificationStatus"] = verification.status
    puzzle_formats = {
        "anagrams",
        "missing_letters",
        "word_completion",
        "clues",
        "associations",
        "odd_one_out",
        "hidden_words",
        "riddles",
        "synonyms",
    }
    if (
        verification.content_type == "word-puzzle"
        or "word-puzzle" in set(body.tags or [])
        or str(body.contentType or "") in puzzle_formats
    ):
        from app.modules.content.puzzle_meta import puzzle_difficulty, puzzle_theme

        answer = next((str(opt.get("label") or "") for opt in option_rows if opt.get("isCorrect")), "")
        difficulty = puzzle_difficulty(answer)
        theme = puzzle_theme(category, body.conceptKey)
        quality_details["puzzle"] = {
            "category": category or "",
            "theme": theme,
            "language": body.contentLang or "en",
            "format": body.contentType or "",
            "difficulty": difficulty,
            "prompt": body.prompt,
            "answer": answer,
        }
    verification_block = publication_block(verification)
    if reason is None and verification_block and verification.status != "rejected":
        quality_details["outcome"] = "review"
        await record_rejection(
            session,
            run_id=body.generationBatchId,
            category=category,
            language=body.contentLang,
            prompt=body.prompt,
            stage="human-review",
            reason="verification:" + verification_block,
            quality_score=evaluation.overall_score / 100,
            details=quality_details,
            payload=body.model_dump(mode="json"),
            review_status="pending",
        )
        raise AppError(
            "quality_review",
            f"Candidate is held for verification review and was not published ({verification_block}).",
            422,
        )
    if reason is None and verification_block:
        reason = verification_block
        stage = "factual"
    if concept is None:
        concept = shared_concept(None, body.prompt)

    if reason is None:
        reason = duplicate_reason(
            prompt=body.prompt,
            language=body.contentLang or "en",
            concept=concept,
            topic_id=str(topic_id) if topic_id else None,
            history=history,
            game_prompts=game_prompts,
        )
        stage = "duplicate"
    if reason is None and category in {"maths", "math-puzzles"}:
        from app.modules.content.math_duplicates import math_repeat_reason

        reason = math_repeat_reason(
            body.prompt,
            [row.prompt for row in history if row.language == (body.contentLang or "en") and row.prompt],
        )
        if reason:
            stage = "duplicate"
    if reason:
        await record_rejection(
            session,
            run_id=body.generationBatchId,
            category=category,
            language=body.contentLang,
            prompt=body.prompt,
            stage=stage,
            reason=reason,
            quality_score=evaluation.overall_score / 100,
            details=quality_details,
            payload=body.model_dump(mode="json"),
        )
        raise AppError("rejected_candidate", f"Candidate rejected: {reason}.", 422)
    from app.modules.content.media import build_media_record, image_requirement

    media, media_problems = build_media_record(body, category)
    has_image = bool(getattr(body, "promptImageKey", None)) or any(
        isinstance(opt, dict) and opt.get("imageKey") for opt in options
    )
    if media is not None and (media.get("prompt") or media.get("options")):
        has_image = True
    elif media is not None:
        has_image = False
    if image_requirement(category, body.contentFormat, body.contentType) == "required" and not has_image:
        raise AppError("image_required", "This content type requires a valid image and was not published.", 422)
    if media is not None:
        quality_details["media"] = media
    pipeline = getattr(body, "pipeline", None)
    if pipeline:
        quality_details["pipeline"] = pipeline
        if getattr(body, "subject", None):
            quality_details["subject"] = str(body.subject)[:160]
        if body.explanation:
            quality_details["explanation"] = str(body.explanation)[:400]
    return {
        "media_problems": media_problems,
        "topic_id": topic_id,
        "concept": concept,
        "quality": round(evaluation.overall_score / 100, 3),
        "content_class": content_class,
        "quality_details": quality_details,
        "generated": generated,
    }

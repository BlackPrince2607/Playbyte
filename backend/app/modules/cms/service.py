from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.errors import AppError
from app.infrastructure.postgres.models import (
    AuditLog,
    ContentTag,
    ContentTopic,
    Moment,
    MomentApproval,
    MomentOption,
    MomentTag,
)
from app.modules.content.lifecycle import aware, topic_is_active


async def create_moment(
    session: AsyncSession,
    *,
    actor_id: UUID | None,
    moment_type: str,
    category_id: UUID,
    prompt: str,
    options: list[dict | str],
    restricted_topic: str = "none",
    content_window_id: UUID | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    prompt_image_key: str | None = None,
    prompt_video_url: str | None = None,
    scoring_mode: str = "none",
    tag_slugs: list[str] | None = None,
    prompt_hi: str | None = None,
    content_lang: str = "en",
    content_format: str | None = None,
    content_type: str | None = None,
) -> Moment:
    normalized: list[dict] = []
    for i, opt in enumerate(options):
        if isinstance(opt, str):
            normalized.append({"label": opt, "labelHi": None, "imageKey": None, "isCorrect": False, "sortOrder": i})
        else:
            label_hi = opt.get("labelHi") or opt.get("label_hi")
            normalized.append(
                {
                    "label": opt.get("label") or opt.get("text"),
                    "labelHi": str(label_hi).strip() if label_hi else None,
                    "imageKey": opt.get("imageKey") or opt.get("image_key"),
                    "isCorrect": bool(opt.get("isCorrect") or opt.get("is_correct")),
                    "sortOrder": opt.get("sortOrder", i),
                }
            )

    if moment_type == "predict" and len(normalized) != 2:
        raise AppError("invalid", "Predict cards need exactly 2 options.", 422)
    if moment_type == "pulse" and not (2 <= len(normalized) <= 4):
        raise AppError("invalid", "Pulse cards need 2–4 options.", 422)
    if moment_type == "reaction" and len(normalized) != 2:
        raise AppError("invalid", "Reaction cards need exactly 2 options.", 422)
    if len({option["sortOrder"] for option in normalized}) != len(normalized):
        raise AppError("invalid", "Option sort orders must be unique.", 422)
    starts_at, ends_at = aware(starts_at), aware(ends_at)
    if starts_at and ends_at and ends_at <= starts_at:
        raise AppError("invalid", "The end time must be after the start time.", 422)

    for opt in normalized:
        label = (opt.get("label") or "").strip()
        image_key = opt.get("imageKey")
        if not label and not image_key:
            raise AppError("invalid", "Each option needs text and/or an image.", 422)
        opt["label"] = label or None

    tags = list(dict.fromkeys(tag_slugs or []))
    knowledge_tags = {"quiz", "trivia"}
    is_quiz = bool(knowledge_tags & set(tags)) or scoring_mode == "correct_option"
    if is_quiz:
        scoring_mode = "correct_option"
        correct_count = sum(1 for o in normalized if o.get("isCorrect"))
        if correct_count != 1:
            raise AppError("invalid", "Quiz moments need exactly one correct option.", 422)
        if len(normalized) != 4:
            raise AppError("invalid", "Trivia and quiz cards need exactly 4 options.", 422)
        # Puzzle/maths skill cards keep the "quiz" badge; topic knowledge uses "trivia".
        prefer_quiz_badge = "quiz" in tags and "trivia" not in tags
        tags = [t for t in tags if t not in knowledge_tags]
        tags = [*tags, "quiz" if prefer_quiz_badge else "trivia"]
    else:
        scoring_mode = "none"
        for o in normalized:
            o["isCorrect"] = False
        if "poll" not in tags and not (knowledge_tags & set(tags)):
            tags = [*tags, "poll"]

    lowered = " ".join((o.get("label") or "") for o in normalized).lower() + " " + prompt.lower()
    from app.modules.content.duplicates import gambling_word

    if gambling_word(lowered):
        raise AppError("invalid", "Prediction copy cannot use gambling language.", 422)

    hi = (prompt_hi or "").strip() or None
    lang = (content_lang or "en").strip().lower()
    if lang not in {"en", "hi"}:
        raise AppError("invalid", "content_lang must be en or hi.", 422)
    fmt = (content_format or "").strip() or None
    ctype = (content_type or "").strip() or None
    m = Moment(
        type=moment_type,
        category_id=category_id,
        prompt=prompt,
        prompt_hi=hi,
        content_lang=lang,
        prompt_image_key=prompt_image_key,
        prompt_video_url=(prompt_video_url or "").strip() or None,
        scoring_mode=scoring_mode,
        content_format=fmt,
        content_type=ctype,
        restricted_topic=restricted_topic,
        content_window_id=content_window_id,
        starts_at=starts_at,
        ends_at=ends_at,
        status="draft",
        created_by=actor_id,
    )
    session.add(m)
    await session.flush()
    for opt in normalized:
        session.add(
            MomentOption(
                moment_id=m.id,
                label=opt["label"],
                label_hi=opt.get("labelHi"),
                image_key=opt.get("imageKey"),
                is_correct=bool(opt.get("isCorrect")),
                sort_order=int(opt["sortOrder"]),
            )
        )

    if tags:
        tag_rows = list(await session.scalars(select(ContentTag).where(ContentTag.slug.in_(tags))))
        found = {t.slug: t for t in tag_rows}
        missing = [s for s in tags if s not in found]
        if missing:
            raise AppError("invalid", f"Unknown content tags: {', '.join(missing)}", 422)
        for slug in tags:
            session.add(MomentTag(moment_id=m.id, tag_id=found[slug].id))

    session.add(AuditLog(actor_id=actor_id, action="moment.create", resource="moment", resource_id=str(m.id)))
    await session.flush()
    return m


async def transition_moment(
    session: AsyncSession,
    moment_id: UUID,
    target: str,
    actor_id: UUID | None,
) -> Moment:
    from app.modules.content.topics import acquire_publication_lock

    # Same lock order as publication: advisory lock, then row locks.
    await acquire_publication_lock(session)
    m = await session.get(Moment, moment_id, options=[selectinload(Moment.options)], with_for_update=True)
    if m is None:
        raise AppError("not_found", "Moment not found.", 404)
    from app.modules.moments.state import can_go_live, can_transition

    if not can_transition(m.status, target):
        raise AppError("invalid_state", f"Cannot move from {m.status} to {target}.", 409)
    if target in {"scheduled", "ready", "live"}:
        tag_slugs = set(
            await session.scalars(
                select(ContentTag.slug)
                .join(MomentTag, MomentTag.tag_id == ContentTag.id)
                .where(MomentTag.moment_id == m.id)
            )
        )
        if m.scoring_mode == "correct_option" or tag_slugs & {"quiz", "trivia"}:
            options = list(m.options or [])
            if len(options) != 4 or sum(bool(option.is_correct) for option in options) != 1:
                raise AppError(
                    "invalid",
                    "Trivia and quiz cards need exactly 4 options and exactly one correct answer.",
                    422,
                )
            from app.modules.content.factual import factual_issue

            factual_problem = factual_issue(getattr(m, "prompt", "") or "", options, knowledge=True)
            if factual_problem:
                raise AppError(
                    "invalid",
                    f"Trivia and quiz cards must have one factually correct answer ({factual_problem}).",
                    422,
                )
        from app.modules.content.verification import publication_block, verify_moment

        details = m.quality_details if isinstance(getattr(m, "quality_details", None), dict) else {}
        from app.modules.content.verification import prefetch_evidence, stored_retrieved_evidence

        await prefetch_evidence(stored_retrieved_evidence(details))
        verification = verify_moment(
            getattr(m, "prompt", "") or "",
            list(m.options or []),
            scoring_mode=m.scoring_mode,
            content_format=getattr(m, "content_format", None),
            tags=list(tag_slugs),
            evidence=stored_retrieved_evidence(details),
            claimed_status=details.get("verificationStatus"),
        )
        block = publication_block(verification)
        if block:
            raise AppError("invalid", f"Content cannot be published until verification passes ({block}).", 422)
        m.quality_details = {**details, "verification": verification.to_dict(), "verificationStatus": verification.status}
        if verification.status == "verified":
            m.last_verified_at = datetime.now(UTC)
    if target == "live":
        if m.topic_id is not None:
            topic = await session.get(ContentTopic, m.topic_id)
            if topic is None or not topic_is_active(topic.topic_status, topic.expires_at):
                raise AppError("topic_inactive", "This moment's topic is no longer active.", 409)
        approvals = list(await session.scalars(select(MomentApproval).where(MomentApproval.moment_id == m.id)))
        ok, reason = can_go_live(
            restricted_topic=m.restricted_topic,
            distinct_approver_ids={a.approver_id for a in approvals if a.decision == "approve"},
            now=datetime.now(UTC),
            starts_at=m.starts_at,
            ends_at=m.ends_at,
        )
        if not ok:
            raise AppError("forbidden", reason, 409)
        if m.starts_at is None:
            m.starts_at = datetime.now(UTC)
    m.status = target
    m.updated_at = datetime.now(UTC)
    session.add(AuditLog(actor_id=actor_id, action=f"moment.{target}", resource="moment", resource_id=str(m.id)))
    if target == "live":
        from app.infrastructure.queue.outbox import enqueue

        await enqueue(
            session,
            "moment.live",
            {"momentId": str(m.id), "categoryId": str(m.category_id)},
        )
    return m


async def approve_moment(session: AsyncSession, moment_id: UUID, approver_id: UUID, decision: str) -> None:
    if approver_id is None:
        raise AppError("invalid", "Approver identity required for restricted topics.", 422)
    session.add(MomentApproval(moment_id=moment_id, approver_id=approver_id, decision=decision))
    session.add(AuditLog(actor_id=approver_id, action="moment.approve", resource="moment", resource_id=str(moment_id)))

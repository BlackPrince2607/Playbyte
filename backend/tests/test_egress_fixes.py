"""Regression coverage for the Supabase egress publication and history fixes."""

from __future__ import annotations

import hashlib
import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.v1.admin import MomentCreateIn
from app.common.admin import require_admin
from app.common.auth import Actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.main import create_app
from app.modules.content.demand import InventoryPolicy
from app.modules.content.duplicates import PublishedPrompt, duplicate_reason
from app.modules.content.freshness import ContentRecord, game_concept_keys
from app.modules.content.lifecycle import CategoryPolicy
from app.modules.content.publication import prepare_publication
from app.modules.content.publication_history import (
    get_publication_context,
    history_load_counts,
    reset_publication_context,
)
from app.modules.content.quality import Candidate, evaluate_candidate
from app.modules.feed.service import build_feed


class _ExecResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def one(self):
        return self._rows[0]

    def __iter__(self):
        return iter(self._rows)


class HistorySession:
    def __init__(self, moments, items=()):
        self.moments = list(moments)
        self.items = list(items)
        self.full_history_queries = 0
        self.statements: list[str] = []

    def _revision_row(self):
        parts = []
        for row in sorted(self.moments, key=lambda item: str(item.id)):
            parts.append(
                ":".join(
                    [
                        str(row.id),
                        row.prompt or "",
                        getattr(row, "prompt_hi", None) or "",
                        row.content_lang or "",
                        row.content_concept_id or "",
                        str(row.topic_id) if row.topic_id else "",
                        row.status or "",
                    ]
                )
            )
        digest = hashlib.md5(",".join(parts).encode()).hexdigest()
        revision = int(digest[:12], 16)
        return SimpleNamespace(revision=revision, inserts=len(self.moments), mutations=revision)

    async def scalar(self, stmt):
        return 0

    async def execute(self, stmt):
        sql = str(stmt)
        descriptions = [col.get("name") for col in getattr(stmt, "column_descriptions", [])]
        compiled = " ".join(filter(None, descriptions)) or sql
        self.statements.append(compiled)
        if "publication_history_state" in sql:
            return _ExecResult([self._revision_row()])
        if descriptions[:2] == ["count", "max"] or (descriptions and descriptions[0] in {"count_1", "count"}):
            if "content_items" in sql:
                updated = max((item.updated_at for item in self.items), default=None)
                return _ExecResult([(len(self.items), updated)])
            created = max((row.created_at for row in self.moments), default=None)
            return _ExecResult([(len(self.moments), created)])
        if "attributes" in descriptions:
            return _ExecResult([(item.attributes, item.facts) for item in self.items])
        if "prompt" in descriptions and "content_lang" in descriptions:
            selected = "created_at" in sql.lower() and ">=" in sql
            rows = self.moments
            if selected:
                latest = max((row.created_at for row in self.moments), default=None)
                rows = [row for row in self.moments if latest is None or row.created_at >= latest]
            else:
                self.full_history_queries += 1
            return _ExecResult(
                [
                    (row.prompt, row.content_lang, row.content_concept_id, row.topic_id, row.status)
                    for row in rows
                ]
            )
        raise AssertionError(f"Unexpected statement: {compiled} {stmt}")


def _moment_row(prompt: str, *, language: str = "en", concept: str | None = None, status: str = "retired"):
    now = datetime.now(UTC)
    return SimpleNamespace(
        id=uuid4(),
        prompt=prompt,
        content_lang=language,
        content_concept_id=concept,
        topic_id=None,
        status=status,
        created_at=now,
        updated_at=now,
    )


def _body(**overrides) -> MomentCreateIn:
    payload = {
        "type": "pulse",
        "categoryId": uuid4(),
        "prompt": "How would you make leftover dosa a late-night snack?",
        "options": ["Make it crunchy", "Keep it soft"],
        "tags": ["poll"],
        "contentFormat": "poll",
        "scoringMode": "none",
        "contentLang": "en",
        "categorySlug": "indian-foods",
    }
    payload.update(overrides)
    return MomentCreateIn(**payload)


def _session_for(body: MomentCreateIn) -> AsyncMock:
    session = AsyncMock()
    session.get = AsyncMock(return_value=SimpleNamespace(slug=body.categorySlug or "indian-foods"))
    session.scalar = AsyncMock(return_value=None)
    return session


@pytest.fixture(autouse=True)
def _reset_history():
    reset_publication_context()
    yield
    reset_publication_context()


@pytest.mark.asyncio
async def test_publication_history_loads_once_per_batch() -> None:
    session = HistorySession(
        [
            _moment_row("Which city is known as the Pink City?"),
            _moment_row("Who won the final match between India and Australia?"),
        ]
    )
    first = await get_publication_context(session)
    second = await get_publication_context(session)
    assert history_load_counts()["full"] == 1
    assert session.full_history_queries == 1
    assert first.history == second.history
    assert first.revision == second.revision
    assert first.revision is not None
    assert first.revision.revision
    assert history_load_counts()["revisionLookups"] == 2
    assert {row.prompt for row in first.history} == {
        "Which city is known as the Pink City?",
        "Who won the final match between India and Australia?",
    }


@pytest.mark.asyncio
async def test_in_place_prompt_edit_invalidates_cached_history() -> None:
    row = _moment_row("Which city is known as the Pink City?")
    session = HistorySession([row])
    first = await get_publication_context(session)
    before = first.revision
    assert first.history[0].prompt == "Which city is known as the Pink City?"
    row.prompt = "Which city is famous for its palaces and lakes?"
    row.updated_at = datetime.now(UTC)
    second = await get_publication_context(session)
    assert history_load_counts()["full"] == 2
    assert second.history[0].prompt == "Which city is famous for its palaces and lakes?"
    assert second.revision != before


@pytest.mark.asyncio
async def test_language_and_concept_edits_invalidate_cached_history() -> None:
    row = _moment_row("Which city is known as the Pink City?", language="en", concept="concept:pink-city")
    session = HistorySession([row])
    await get_publication_context(session)
    row.content_lang = "hi"
    row.updated_at = datetime.now(UTC)
    after_language = await get_publication_context(session)
    assert after_language.history[0].language == "hi"
    row.content_concept_id = "concept:jaipur"
    row.updated_at = datetime.now(UTC)
    after_concept = await get_publication_context(session)
    assert after_concept.history[0].concept_id == "concept:jaipur"
    assert history_load_counts()["full"] == 3


@pytest.mark.asyncio
async def test_count_stable_status_change_invalidates_cached_history() -> None:
    row = _moment_row("Which city is known as the Pink City?", status="live")
    session = HistorySession([row])
    await get_publication_context(session)
    row.status = "retired"
    row.updated_at = datetime.now(UTC)
    updated = await get_publication_context(session)
    assert len(updated.history) == 1
    assert updated.history[0].status == "retired"
    assert history_load_counts()["full"] == 2


@pytest.mark.asyncio
async def test_independent_workers_detect_stale_fingerprints() -> None:
    row = _moment_row("Which city is known as the Pink City?")
    session = HistorySession([row])
    worker_a = await get_publication_context(session)
    before = worker_a.revision
    row.prompt = "Which Indian city is called the Pink City?"
    row.updated_at = datetime.now(UTC)
    worker_a_after = await get_publication_context(session)
    assert worker_a_after.history[0].prompt == "Which Indian city is called the Pink City?"
    reset_publication_context()
    worker_b = await get_publication_context(session)
    assert worker_b.history[0].prompt == worker_a_after.history[0].prompt
    assert worker_b.revision == worker_a_after.revision
    assert before != worker_b.revision


@pytest.mark.asyncio
async def test_local_quality_reject_does_not_load_history() -> None:
    body = _body(prompt="Hi?", options=["A", "A"])
    session = _session_for(body)
    loads = AsyncMock()
    rejected = AsyncMock()
    with (
        patch("app.modules.content.publication.stored_policy", AsyncMock(return_value=CategoryPolicy(None, "none", True, 0.5))),
        patch("app.modules.content.publication.acquire_publication_lock", AsyncMock()),
        patch("app.modules.content.publication.record_rejection", rejected),
        patch("app.modules.content.publication.get_publication_context", loads),
    ):
        with pytest.raises(AppError) as raised:
            await prepare_publication(session, body)
    assert raised.value.code == "rejected_candidate"
    loads.assert_not_called()
    details = rejected.await_args.kwargs["details"]
    assert details["localQualityScore"] < 0.5
    assert details["overallScore"] is not None
    assert details["rejectionReasons"]
    assert "verification" in details
    assert details["verificationStatus"]


@pytest.mark.asyncio
async def test_duplicate_detection_rejects_previously_published_prompt() -> None:
    body = _body(prompt="Which city is known as the Pink City?")
    session = _session_for(body)
    history = [PublishedPrompt("Which city is known as the Pink City?", "en", status="retired")]
    context = SimpleNamespace(history=history, game_prompts=[])
    with (
        patch("app.modules.content.publication.stored_policy", AsyncMock(return_value=CategoryPolicy(None, "none", True, 0.5))),
        patch("app.modules.content.publication.acquire_publication_lock", AsyncMock()),
        patch("app.modules.content.publication.record_rejection", AsyncMock()),
        patch("app.modules.content.publication.get_publication_context", AsyncMock(return_value=context)),
    ):
        with pytest.raises(AppError) as raised:
            await prepare_publication(session, body)
    assert "duplicate" in raised.value.message


def test_hindi_and_english_duplicates_stay_language_scoped() -> None:
    history = [PublishedPrompt("Which city is known as the Pink City?", "en")]
    assert (
        duplicate_reason(
            prompt="Which city is known as the Pink City?",
            language="en",
            concept=None,
            topic_id=None,
            history=history,
        )
        == "exact-duplicate"
    )
    assert (
        duplicate_reason(
            prompt="गुलाबी शहर के नाम से कौन-सा शहर जाना जाता है?",
            language="hi",
            concept=None,
            topic_id=None,
            history=history,
        )
        is None
    )
    hindi_history = [PublishedPrompt("गुलाबी शहर के नाम से कौन-सा शहर जाना जाता है?", "hi")]
    assert (
        duplicate_reason(
            prompt="गुलाबी शहर के नाम से कौन-सा शहर जाना जाता है?",
            language="hi",
            concept=None,
            topic_id=None,
            history=hindi_history,
        )
        == "exact-duplicate"
    )


def test_semantic_duplicate_check_still_rejects_reworded_cards() -> None:
    history = [
        PublishedPrompt(
            prompt="King trailer: did the interval twist earn a theatre repeat?",
            language="en",
            concept_id="concept:king-trailer",
            status="retired",
        )
    ]
    result = evaluate_candidate(
        Candidate(
            prompt="Did the interval twist in the King trailer earn a theatre repeat?",
            options=[{"label": "Watch it again"}, {"label": "One viewing was enough"}],
            category="bollywood",
            language="en",
            content_format="poll",
            scoring_mode="none",
            tags=["poll"],
            history=history,
        )
    )
    assert any("duplicate" in reason for reason in result.rejection_reasons)
    assert result.outcome == "rejected"


def test_quality_review_still_rejects_inappropriate_candidates() -> None:
    result = evaluate_candidate(
        Candidate(
            prompt="Who is your favourite?",
            options=[{"label": "A"}, {"label": "B"}],
            category="bollywood",
            language="en",
            content_format="poll",
            scoring_mode="none",
            tags=["poll"],
        )
    )
    assert result.outcome in {"rejected", "review"}
    assert result.rejection_reasons


@pytest.mark.asyncio
async def test_feed_ordering_and_user_exposure_stay_stable() -> None:
    first = SimpleNamespace(
        id=uuid4(),
        type="poll",
        prompt="Pick the snack for a long train ride",
        prompt_hi=None,
        content_lang="en",
        content_concept_id=None,
        prompt_image_key=None,
        scoring_mode="crowd",
        category_id=uuid4(),
        category=SimpleNamespace(slug="indian-foods", name="Foods"),
        status="live",
        content_window_id=None,
        starts_at=datetime.now(UTC),
        ends_at=None,
        created_at=datetime.now(UTC),
        options=[SimpleNamespace(id=uuid4(), label="A", label_hi=None, sort_order=0, image_key=None, is_correct=False)],
    )
    seen = SimpleNamespace(**{**first.__dict__, "id": uuid4(), "prompt": "Which sequel surprised you this year?"})
    exposure = (
        ContentRecord(
            id=str(seen.id),
            kind="moment",
            prompt=seen.prompt,
            language="en",
            category="indian-foods",
            created_at=seen.created_at,
            status="live",
        ),
        "SEEN",
        datetime.now(UTC) - timedelta(days=1),
    )

    async def page():
        session = AsyncMock()
        session.scalars = AsyncMock(side_effect=[[], []])
        with (
            patch("app.modules.feed.service.interest_ids", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=[first, seen])),
            patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
            patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
            patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
            patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
            patch("app.modules.feed.service.exposed_moments", AsyncMock(return_value=[exposure])),
            patch("app.modules.feed.service.concept_history", AsyncMock(return_value=[])),
            patch("app.modules.feed.service.actor_guest_ids", AsyncMock(return_value=[])),
            patch("app.modules.feed.service.view_last_seen", AsyncMock(return_value={})),
            patch("app.modules.feed.service.answered_times", AsyncMock(return_value={})),
            patch("app.modules.feed.service.recently_seen_ids", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.category_activity_scores", AsyncMock(return_value={})),
        ):
            return await build_feed(session, user_id=uuid4(), guest_id=None, limit=20, rng=random.Random(4))

    left = await page()
    right = await page()
    left_ids = [item["id"] for item in left["items"] if item["type"] == "moment"]
    right_ids = [item["id"] for item in right["items"] if item["type"] == "moment"]
    assert left_ids == right_ids
    assert left_ids[0] == str(first.id)
    assert left_ids[-1] == str(seen.id)


def test_content_game_history_expands_shared_concepts() -> None:
    exposed = game_concept_keys(item_id="myth.sita", item_type="mythology", concept_id="sita", answer="Sita")
    sibling = game_concept_keys(item_id="myth.sita.hi", item_type="mythology", concept_id="sita", answer="सीता")
    other = game_concept_keys(item_id="myth.rama", item_type="mythology", concept_id="rama", answer="Rama")
    assert exposed & sibling
    assert not (exposed & other)


def _admin_moment(**overrides):
    moment = SimpleNamespace(
        id=uuid4(),
        type="pulse",
        status="live",
        category=SimpleNamespace(slug="indian-foods"),
        prompt="How would you make leftover dosa a late-night snack?",
        prompt_image_key=None,
        scoring_mode="none",
        restricted_topic="none",
        starts_at=None,
        ends_at=None,
        content_lang="en",
        content_concept_id=None,
        topic_id=None,
        content_class="evergreen",
        generation_batch_id=None,
        created_at=datetime.now(UTC),
        options=[],
    )
    for key, value in overrides.items():
        setattr(moment, key, value)
    return moment


def test_legacy_moments_list_returns_the_complete_archive() -> None:
    rows = [_admin_moment(prompt=f"Legacy card {index} with enough prompt text?") for index in range(51)]
    session = AsyncMock()
    session.scalars = AsyncMock(return_value=rows)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_admin] = lambda: Actor(kind="user", is_admin=True)
    try:
        with patch("app.api.v1.admin.tags_for_moments", AsyncMock(return_value={})):
            client = TestClient(app)
            response = client.get("/v1/admin/moments")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    payload = response.json()
    assert "total" not in payload
    assert "limit" not in payload
    assert len(payload["moments"]) == 51
    assert {row["prompt"] for row in payload["moments"]} == {row.prompt for row in rows}


def test_history_endpoint_returns_slim_publication_rows() -> None:
    moment_id = uuid4()
    topic_id = uuid4()
    session = AsyncMock()
    session.execute = AsyncMock(
        return_value=[
            (
                moment_id,
                "retired",
                "Which city is known as the Pink City?",
                None,
                "en",
                "concept:pink-city",
                topic_id,
                "general-knowledge",
                None,
            )
        ]
    )
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_admin] = lambda: Actor(kind="user", is_admin=True)
    try:
        client = TestClient(app)
        response = client.get("/v1/admin/moments/history")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    row = payload["moments"][0]
    assert row["id"] == str(moment_id)
    assert row["prompt"] == "Which city is known as the Pink City?"
    assert row["status"] == "retired"
    assert row["contentConceptId"] == "concept:pink-city"
    assert row["topicId"] == str(topic_id)
    assert "options" not in row
    assert "tags" not in row


def test_old_refresh_client_can_read_the_legacy_moments_contract() -> None:
    rows = [_admin_moment(prompt=f"Published card {index} for refresh history?") for index in range(3)]
    session = AsyncMock()
    session.scalars = AsyncMock(return_value=rows)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_admin] = lambda: Actor(kind="user", is_admin=True)
    try:
        with patch("app.api.v1.admin.tags_for_moments", AsyncMock(return_value={})):
            client = TestClient(app)
            # Production refresh on main still calls GET /v1/admin/moments with no paging params.
            payload = client.get("/v1/admin/moments").json()
    finally:
        app.dependency_overrides.clear()
    history = payload["moments"]
    assert [row["status"] for row in history] == ["live", "live", "live"]
    assert len(history) == 3
    assert all("prompt" in row and "endsAt" in row and "contentLang" in row for row in history)


def test_new_refresh_client_reads_the_history_endpoint() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(
        return_value=[
            (uuid4(), "live", "What's a fair snack price at the cinema?", None, "en", None, None, "indian-foods", None),
            (uuid4(), "retired", "Which city is known as the Pink City?", None, "en", None, None, "general-knowledge", None),
        ]
    )
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_admin] = lambda: Actor(kind="user", is_admin=True)
    try:
        client = TestClient(app)
        payload = client.get("/v1/admin/moments/history").json()
    finally:
        app.dependency_overrides.clear()
    history = payload["moments"]
    live = [row for row in history if row.get("status") == "live"]
    assert len(history) == 2
    assert len(live) == 1
    assert live[0]["categorySlug"] == "indian-foods"


def test_cms_pagination_returns_a_bounded_page() -> None:
    moment = SimpleNamespace(
        id=uuid4(),
        type="pulse",
        status="live",
        category=SimpleNamespace(slug="indian-foods"),
        prompt="How would you make leftover dosa a late-night snack?",
        prompt_image_key=None,
        scoring_mode="none",
        restricted_topic="none",
        starts_at=None,
        ends_at=None,
        content_lang="en",
        content_concept_id=None,
        topic_id=None,
        content_class="evergreen",
        generation_batch_id=None,
        created_at=datetime.now(UTC),
        options=[],
    )
    session = AsyncMock()
    session.scalar = AsyncMock(return_value=40)
    session.scalars = AsyncMock(return_value=[moment])
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_admin] = lambda: Actor(kind="user", is_admin=True)
    try:
        with patch("app.api.v1.admin.tags_for_moments", AsyncMock(return_value={})):
            client = TestClient(app)
            response = client.get("/v1/admin/moments?limit=1&offset=0")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    payload = response.json()
    assert payload["limit"] == 1
    assert payload["offset"] == 0
    assert payload["total"] == 40
    assert payload["nextOffset"] == 1
    assert len(payload["moments"]) == 1


def test_inventory_targets_remain_intact() -> None:
    policy = InventoryPolicy()
    assert (policy.min_inventory, policy.target_inventory, policy.max_inventory) == (6, 12, 24)
    assert policy.generation_batch_size == 4

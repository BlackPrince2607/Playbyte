"""Editorial CMS endpoints, authorization, and audit behavior.

Database access is replaced with in-memory fakes so these tests never touch a database.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.api.v1 import admin_cms
from app.common.admin import require_admin
from app.common.auth import Actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import AdminUser
from app.main import app
from app.modules.cms import analytics
from app.modules.cms import editorial as ed


class FakeResult:
    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def scalar(self):
        return self._scalar


class Nested:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSession:
    def __init__(self, objects=None, admin_role="editor"):
        self.objects = objects or {}
        self.admin_role = admin_role
        self.statements: list[str] = []
        self.flushed = 0
        self.committed = 0

    async def get(self, model, key, **kwargs):
        if model is AdminUser:
            return SimpleNamespace(user_id=key, role=self.admin_role) if self.admin_role else None
        if model is admin_cms.Profile:
            return SimpleNamespace(display_name="Editor")
        return self.objects.get((model, key))

    async def execute(self, statement, params=None):
        self.statements.append(str(statement))
        return FakeResult()

    def begin_nested(self):
        return Nested()

    async def flush(self):
        self.flushed += 1

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        pass

    async def scalar(self, statement):
        return None

    async def scalars(self, statement):
        return FakeResult()

    async def delete(self, obj):
        pass

    def add(self, obj):
        pass


def client_for(session: FakeSession, user_id=None) -> httpx.AsyncClient:
    async def override_session():
        yield session

    async def override_admin():
        return Actor(kind="user", user_id=user_id or uuid4(), is_admin=True)

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[require_admin] = override_admin
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def audit_entries(monkeypatch):
    entries = []

    async def capture(session, **kwargs):
        entries.append(kwargs)

    monkeypatch.setattr(ed, "write_audit", capture)
    return entries


def review_row(**overrides):
    row = SimpleNamespace(
        id=uuid4(),
        stage="human-review",
        review_status="pending",
        payload={
            "type": "pulse",
            "categoryId": str(uuid4()),
            "prompt": "King trailer: did the interval twist earn a theatre repeat?",
            "options": [{"label": "Watch it again"}, {"label": "One viewing was enough"}],
            "contentLang": "en",
        },
        category="bollywood",
        language="en",
        prompt="King trailer",
        generation_run_id=None,
        reason="human-review:secondary-evaluation",
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


# Authorization


async def test_cms_endpoints_reject_requests_without_admin_credentials():
    app.dependency_overrides[get_session] = lambda: FakeSession()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for path in ("/v1/admin/cms/session", "/v1/admin/cms/overview", "/v1/admin/cms/review", "/v1/admin/cms/library"):
            response = await client.get(path)
            assert response.status_code in {401, 403}, path
        response = await client.post("/v1/admin/cms/generation/requests", json={"kind": "plan", "reason": "test", "confirm": True})
        assert response.status_code in {401, 403}


async def test_guest_tokens_cannot_reach_cms():
    app.dependency_overrides[get_session] = lambda: FakeSession()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/v1/admin/cms/overview", headers={"Authorization": "Bearer gst_guest"})
    assert response.status_code == 403


async def test_session_reports_role_permissions():
    async with client_for(FakeSession(admin_role="viewer")) as client:
        response = await client.get("/v1/admin/cms/session")
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "viewer"
    assert body["permissions"] == {"view": True, "edit": False, "administer": False}
    assert len(body["categories"]) == 13
    assert body["languages"] == ["en", "hi"]


async def test_viewer_cannot_decide_reviews(audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row}, admin_role="viewer")
    async with client_for(session) as client:
        response = await client.post(f"/v1/admin/cms/review/{row.id}/actions", json={"action": "approve"})
    assert response.status_code == 403
    assert row.review_status == "pending"
    assert audit_entries == []


async def test_editor_cannot_trigger_generation_or_invalidate(audit_entries):
    session = FakeSession(admin_role="editor")
    async with client_for(session) as client:
        generation = await client.post(
            "/v1/admin/cms/generation/requests", json={"kind": "refresh", "reason": "manual refresh", "confirm": True}
        )
        invalidation = await client.post(
            f"/v1/admin/cms/library/moment/{uuid4()}/invalidate", json={"reason": "wrong fact", "confirm": True}
        )
    assert generation.status_code == 403
    assert invalidation.status_code == 403


async def test_unknown_role_is_read_only():
    async with client_for(FakeSession(admin_role="mystery")) as client:
        response = await client.get("/v1/admin/cms/session")
    assert response.json()["permissions"]["edit"] is False


# Review workflow


async def test_approval_uses_publication_path_with_human_review_flag(monkeypatch, audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})
    calls = []
    moment_id = str(uuid4())

    async def fake_post_moment(candidate, _session, _actor):
        calls.append(candidate)
        return {"id": moment_id, "status": "draft"}

    import app.api.v1.admin as admin_api

    monkeypatch.setattr(admin_api, "post_moment", fake_post_moment)
    async with client_for(session) as client:
        response = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions", json={"action": "approve", "reason": "checked sources"}
        )
    assert response.status_code == 200, response.text
    assert calls and calls[0].qualityReviewApproved is True
    assert row.review_status == "approved"
    assert response.json()["momentId"] == moment_id
    assert audit_entries[0]["action"] == "review.approve"
    assert audit_entries[0]["reason"] == "checked sources"
    assert audit_entries[0]["previous_value"]["reviewStatus"] == "pending"


async def test_approval_keeps_mandatory_quality_failure_rejected(monkeypatch, audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})

    async def failing_post_moment(candidate, _session, _actor):
        raise AppError("rejected_candidate", "Candidate rejected: unsupported-current-event.", 422)

    import app.api.v1.admin as admin_api

    monkeypatch.setattr(admin_api, "post_moment", failing_post_moment)
    async with client_for(session) as client:
        response = await client.post(f"/v1/admin/cms/review/{row.id}/actions", json={"action": "approve"})
    assert response.status_code == 422
    assert response.json()["code"] == "rejected_candidate"
    assert row.review_status == "pending"
    assert audit_entries == []


async def test_reject_requires_reason_and_records_audit(audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})
    async with client_for(session) as client:
        missing = await client.post(f"/v1/admin/cms/review/{row.id}/actions", json={"action": "reject"})
        assert missing.status_code == 422
        response = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions", json={"action": "reject", "reason": "Lazy poll"}
        )
    assert response.status_code == 200
    assert row.review_status == "rejected"
    assert audit_entries[-1]["action"] == "review.reject"
    assert audit_entries[-1]["reason"] == "Lazy poll"


async def test_flag_for_factual_investigation(audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})
    async with client_for(session) as client:
        response = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions",
            json={"action": "flag_factual", "reason": "Release date looks wrong"},
        )
    assert response.status_code == 200
    assert row.review_status == "factual_investigation"
    assert audit_entries[-1]["new_value"] == {"reviewStatus": "factual_investigation"}


async def test_decided_review_cannot_be_changed(audit_entries):
    row = review_row(review_status="approved")
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})
    async with client_for(session) as client:
        response = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions", json={"action": "reject", "reason": "changed mind"}
        )
    assert response.status_code == 409


async def test_edit_resubmit_goes_through_validation_without_approval_override(monkeypatch, audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})
    calls = []

    async def held_for_review(candidate, _session, _actor):
        calls.append(candidate)
        raise AppError("quality_review", "Candidate is held for human review and was not published.", 422)

    import app.api.v1.admin as admin_api

    monkeypatch.setattr(admin_api, "post_moment", held_for_review)
    async with client_for(session) as client:
        response = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions",
            json={"action": "edit_resubmit", "payload": {"prompt": "Edited prompt about the interval twist?"}},
        )
        forbidden = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions",
            json={"action": "edit_resubmit", "payload": {"qualityReviewApproved": True}},
        )
    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "held-for-review"
    assert calls[0].qualityReviewApproved is False
    assert calls[0].prompt == "Edited prompt about the interval twist?"
    assert row.review_status == "resubmitted"
    assert forbidden.status_code in {409, 422}


async def test_regeneration_request_is_queued(monkeypatch, audit_entries):
    row = review_row()
    session = FakeSession(objects={(admin_cms.GenerationRejection, row.id): row})
    request_id = uuid4()

    async def fake_execute(session, sql, params=None):
        assert "INSERT INTO generation_requests" in sql
        assert params["kind"] if "kind" in params else True
        return [{"id": request_id}]

    monkeypatch.setattr(ed, "execute_cms", fake_execute)
    async with client_for(session) as client:
        response = await client.post(
            f"/v1/admin/cms/review/{row.id}/actions",
            json={"action": "request_regeneration", "reason": "Use a fresher topic"},
        )
    assert response.status_code == 200, response.text
    assert response.json()["requestId"] == str(request_id)
    assert row.review_status == "regeneration_requested"


# Library and generation safety


async def test_destructive_library_actions_require_confirmation(audit_entries):
    async with client_for(FakeSession(admin_role="admin")) as client:
        archive = await client.post(
            f"/v1/admin/cms/library/moment/{uuid4()}/archive", json={"reason": "outdated", "confirm": False}
        )
        invalidate = await client.post(
            "/v1/admin/cms/library/item/game-1/invalidate", json={"reason": "incorrect", "confirm": False}
        )
    assert archive.status_code == 422
    assert archive.json()["code"] == "confirmation_required"
    assert invalidate.status_code == 422


async def test_manual_generation_requires_confirmation():
    async with client_for(FakeSession(admin_role="admin")) as client:
        response = await client.post(
            "/v1/admin/cms/generation/requests", json={"kind": "plan", "reason": "low stock", "confirm": False}
        )
    assert response.status_code == 422
    assert response.json()["code"] == "confirmation_required"


async def test_manual_generation_blocks_duplicate_requests(monkeypatch, audit_entries):
    async def active(session, sql, params=None):
        return [{"id": uuid4(), "kind": "plan", "status": "queued"}], True

    monkeypatch.setattr(ed, "optional_rows", active)
    async with client_for(FakeSession(admin_role="admin")) as client:
        response = await client.post(
            "/v1/admin/cms/generation/requests", json={"kind": "plan", "reason": "low stock", "confirm": True}
        )
    assert response.status_code == 409
    assert response.json()["code"] == "duplicate_job"


async def test_invalid_filters_are_rejected():
    async with client_for(FakeSession()) as client:
        category = await client.get("/v1/admin/cms/overview", params={"category": "not-a-category"})
        language = await client.get("/v1/admin/cms/quality", params={"language": "fr"})
        dates = await client.get("/v1/admin/cms/overview", params={"from": "2026-02-10", "to": "2026-02-01"})
    assert category.status_code == 422
    assert language.status_code == 422
    assert dates.status_code == 422


# Pure logic


def test_library_status_mapping():
    now = datetime(2026, 3, 10, tzinfo=UTC)
    base = {"status": "live", "ends_at": None, "topic_status": "ACTIVE", "topic_expires_at": None, "quality_details": {}}
    assert ed.moment_library_status(base, now) == "published"
    assert ed.moment_library_status({**base, "ends_at": now - timedelta(hours=1)}, now) == "expired"
    assert ed.moment_library_status({**base, "status": "retired"}, now) == "archived"
    assert ed.moment_library_status({**base, "topic_status": "INVALIDATED"}, now) == "invalidated"
    assert ed.moment_library_status({**base, "status": "retired", "quality_details": {"editorialStatus": "invalidated"}}, now) == "invalidated"
    assert ed.item_library_status({"status": "approved", "expires_at": None}, now) == "published"
    assert ed.item_library_status({"status": "approved", "expires_at": now - timedelta(days=1)}, now) == "expired"
    assert ed.item_library_status({"status": "invalidated"}, now) == "invalidated"


def test_review_serialization_exposes_dimensions_duplicates_and_sources():
    row = {
        "id": uuid4(),
        "generation_run_id": uuid4(),
        "category": "cricket",
        "language": "hi",
        "prompt": "प्रश्न",
        "stage": "human-review",
        "reason": "human-review:verification-required",
        "quality_score": 0.82,
        "review_status": "pending",
        "created_at": datetime(2026, 3, 1, tzinfo=UTC),
        "payload": {
            "prompt": "प्रश्न",
            "options": [{"label": "क", "isCorrect": True}, {"label": "ख"}],
            "contentFormat": "trivia",
            "sourceReference": "https://example.com/source",
        },
        "details": {
            "overallScore": 82,
            "dimensions": {
                name: {"score": 80, "explanation": f"{name} explanation"} for name in ed.DIMENSIONS
            },
            "rejectionReasons": ["verification-required", "semantic-duplicate"],
            "suggestedImprovements": ["Add a source"],
            "verificationStatus": "unverified",
        },
    }
    item = ed.serialize_review(row)
    assert set(item["dimensions"]) == set(ed.DIMENSIONS)
    assert all(item["dimensions"][name]["explanation"] for name in ed.DIMENSIONS)
    assert item["overallQualityScore"] == 82
    assert item["duplicateDetection"]["duplicateDetected"] is True
    assert item["sourceReferences"] == ["https://example.com/source"]
    assert item["language"] == "hi"
    assert item["format"] == "trivia"
    assert len(item["options"]) == 2


def test_audit_periods_cover_previous_day_week_and_month():
    anchor = datetime(2026, 3, 18, 15, tzinfo=UTC)  # Wednesday
    assert analytics.audit_period("daily", anchor) == (
        datetime(2026, 3, 17, tzinfo=UTC),
        datetime(2026, 3, 18, tzinfo=UTC),
    )
    assert analytics.audit_period("weekly", anchor) == (
        datetime(2026, 3, 9, tzinfo=UTC),
        datetime(2026, 3, 16, tzinfo=UTC),
    )
    assert analytics.audit_period("monthly", anchor) == (
        datetime(2026, 2, 1, tzinfo=UTC),
        datetime(2026, 3, 1, tzinfo=UTC),
    )


def test_quality_scores_normalize_to_hundred():
    assert ed.quality_on_100(0.91) == 91
    assert ed.quality_on_100(88.5) == 88.5
    assert ed.quality_on_100(None) is None


def test_migration_is_additive_and_locks_down_tables():
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "0022_editorial_cms.sql").read_text(
        encoding="utf-8"
    )
    upper = sql.upper()
    assert "DROP " not in upper
    assert "DELETE FROM" not in upper
    assert "\nUPDATE " not in upper
    for table in ("editorial_audit_log", "editorial_audits", "generation_requests"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"REVOKE ALL ON TABLE {table} FROM anon, authenticated" in sql
    for column in ("actor_label", "previous_value", "new_value", "reason", "created_at"):
        assert column in sql

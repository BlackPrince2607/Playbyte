"""Unit tests for notification delivery helpers (no live FCM)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.modules.notifications import delivery as delivery_mod
from app.modules.notifications.fcm import FcmSendResult
from app.modules.notifications.policy import eligible_to_send


def test_eligible_respects_cap_and_pref() -> None:
    assert eligible_to_send(pref_enabled=True, moment_open=True, sent_today=0) is True
    assert eligible_to_send(pref_enabled=False, moment_open=True, sent_today=0) is False
    assert eligible_to_send(pref_enabled=True, moment_open=False, sent_today=0) is False
    assert eligible_to_send(pref_enabled=True, moment_open=True, sent_today=3) is False


def test_moment_open_window() -> None:
    now = datetime.now(UTC)
    moment = MagicMock()
    moment.status = "live"
    moment.starts_at = now - timedelta(minutes=1)
    moment.ends_at = now + timedelta(minutes=10)
    assert delivery_mod._moment_open(moment, now=now) is True

    moment.ends_at = now - timedelta(seconds=1)
    assert delivery_mod._moment_open(moment, now=now) is False

    moment.ends_at = now + timedelta(minutes=10)
    moment.status = "closed"
    assert delivery_mod._moment_open(moment, now=now) is False


@pytest.mark.asyncio
async def test_send_to_user_skips_when_fcm_not_configured() -> None:
    session = AsyncMock()
    with patch.object(delivery_mod, "fcm_configured", return_value=False):
        sent = await delivery_mod.send_to_user(
            session,
            uuid4(),
            title="t",
            body="b",
            event_key="test:1",
        )
    assert sent == 0


@pytest.mark.asyncio
async def test_prune_invalid_token_deletes_row() -> None:
    session = AsyncMock()
    await delivery_mod._prune_token_if_invalid(
        session,
        "abc",
        '{"error":{"status":"NOT_FOUND","details":[{"errorCode":"UNREGISTERED"}]}}',
    )
    session.execute.assert_awaited()


@pytest.mark.asyncio
async def test_prune_ignores_transient_errors() -> None:
    session = AsyncMock()
    await delivery_mod._prune_token_if_invalid(session, "abc", "timeout")
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_to_user_happy_path() -> None:
    user_id = uuid4()
    token_row = MagicMock()
    token_row.token = "good-token"

    session = AsyncMock()

    with (
        patch.object(delivery_mod, "fcm_configured", return_value=True),
        patch.object(delivery_mod, "_pref_enabled", AsyncMock(return_value=True)),
        patch.object(delivery_mod, "count_sent_today", AsyncMock(return_value=0)),
        patch.object(delivery_mod, "try_claim_delivery", AsyncMock(return_value=True)),
        patch.object(delivery_mod, "_mark_delivery", AsyncMock()) as mark,
        patch.object(
            delivery_mod,
            "send_fcm_notification",
            AsyncMock(return_value=FcmSendResult(ok=True, message_name="projects/x/messages/1")),
        ),
    ):
        session.scalars = AsyncMock(return_value=[token_row])
        sent = await delivery_mod.send_to_user(
            session,
            user_id,
            title="MAJA",
            body="Hello",
            event_key="test:ok",
            pref_field="live_now",
        )

    assert sent == 1
    mark.assert_awaited_with(session, user_id, "test:ok", ok=True)

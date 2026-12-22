"""Existing scored cards must keep the four-option rule when moved toward publication."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.common.errors import AppError
from app.modules.cms.service import transition_moment


def session_for(
    status: str, option_count: int, correct: int, *, scoring: str = "correct_option", tags=()
):
    options = [SimpleNamespace(is_correct=index < correct) for index in range(option_count)]
    moment = SimpleNamespace(
        id=uuid4(),
        status=status,
        scoring_mode=scoring,
        options=options,
        topic_id=None,
        restricted_topic="none",
        starts_at=None,
        ends_at=None,
        updated_at=None,
        category_id=uuid4(),
    )
    session = AsyncMock()
    session.get = AsyncMock(return_value=moment)
    session.scalars = AsyncMock(side_effect=[iter(tags), iter([])])
    session.add = MagicMock()
    return session, moment


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "target"),
    [("draft", "ready"), ("draft", "scheduled"), ("ready", "live"), ("scheduled", "ready")],
)
@pytest.mark.parametrize(("count", "correct"), [(3, 1), (2, 1), (4, 0), (4, 2)])
async def test_malformed_scored_card_cannot_advance(
    status: str, target: str, count: int, correct: int
) -> None:
    session, moment = session_for(status, count, correct)
    with pytest.raises(AppError) as error:
        await transition_moment(session, moment.id, target, None)
    assert error.value.status_code == 422
    assert moment.status == status
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_quiz_tag_without_scoring_mode_still_requires_four_options() -> None:
    session, moment = session_for("ready", 3, 1, scoring="none", tags=["quiz"])
    with pytest.raises(AppError) as error:
        await transition_moment(session, moment.id, "live", None)
    assert error.value.status_code == 422
    assert moment.status == "ready"


@pytest.mark.asyncio
async def test_valid_scored_card_can_go_live() -> None:
    session, moment = session_for("ready", 4, 1)
    moment.prompt = "What is 20% of ₹500?"
    labels = ["₹100", "₹80", "₹120", "₹200"]
    for option, label in zip(moment.options, labels):
        option.label = label
    result = await transition_moment(session, moment.id, "live", None)
    assert result.status == "live"


@pytest.mark.asyncio
async def test_unverified_scored_card_cannot_go_live() -> None:
    session, moment = session_for("ready", 4, 1)
    moment.prompt = "Which film featured an undocumented line?"
    moment.quality_details = {"verificationStatus": "source-verified"}
    with pytest.raises(AppError) as error:
        await transition_moment(session, moment.id, "live", None)
    assert error.value.status_code == 422
    assert moment.status == "ready"


@pytest.mark.asyncio
async def test_poll_with_two_options_can_go_live() -> None:
    session, moment = session_for("ready", 2, 0, scoring="none", tags=["poll"])
    result = await transition_moment(session, moment.id, "live", None)
    assert result.status == "live"


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "target"), [("live", "closed"), ("closed", "retired")])
async def test_malformed_live_card_can_still_be_withdrawn(status: str, target: str) -> None:
    session, moment = session_for(status, 3, 1)
    result = await transition_moment(session, moment.id, target, None)
    assert result.status == target

import pytest
from pydantic import ValidationError

from app.api.v1.me import InterestsIn


def test_interests_require_at_least_one_category() -> None:
    with pytest.raises(ValidationError):
        InterestsIn(categoryIds=[])


def test_interests_accept_one_category() -> None:
    body = InterestsIn(categoryIds=["23dce2c4-a977-4b11-814a-a9ca772e5324"])
    assert len(body.categoryIds) == 1

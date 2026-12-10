"""The suggestions a person has turned down: a hidden setting of their own."""

import uuid

import pytest
from pydantic import ValidationError

from app.platform.config import NameMatchSettings


def _pair() -> str:
    return f"{uuid.uuid7()}:{uuid.uuid7()}"


def test_nothing_is_turned_down_to_start_with() -> None:
    """A new person has dismissed no suggestion."""
    assert NameMatchSettings().dismissed == []


def test_each_entry_is_a_pair_of_item_ids() -> None:
    """The item a name is on, and the item it was suggested to be."""
    pairs = [_pair(), _pair()]

    assert NameMatchSettings(dismissed=pairs).dismissed == pairs
    with pytest.raises(ValidationError):
        NameMatchSettings(dismissed=["Roald Dahl"])


def test_the_list_has_a_limit() -> None:
    """The client drops the oldest rather than going over."""
    with pytest.raises(ValidationError):
        NameMatchSettings(dismissed=[_pair() for _ in range(501)])

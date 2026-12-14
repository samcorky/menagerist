"""TVmaze's settings: off until turned on, no key, and held within its rate."""

import pytest
from pydantic import ValidationError

from app.platform.config import TvmazeSettings, get_tvmaze_settings


def test_tvmaze_is_off_and_cannot_be_asked_faster_than_it_allows() -> None:
    """A fresh install contacts nothing."""
    settings = TvmazeSettings(_env_file=None)

    assert settings.enabled is False
    assert settings.lookups_per_second == 1
    with pytest.raises(ValidationError):
        TvmazeSettings(_env_file=None, lookups_per_second=2)


def test_the_settings_are_read_once() -> None:
    """The same object each time."""
    assert get_tvmaze_settings() is get_tvmaze_settings()

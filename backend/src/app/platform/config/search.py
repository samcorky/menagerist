from functools import lru_cache
from typing import Annotated

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Scope, Tunable


class SearchSettings(MenageristBaseSettings, group="search", label="Search"):
    """How search answers each person."""

    hide_examples: Annotated[
        bool,
        Field(
            title="Hide example items from search",
            description=(
                "Leaves the items that came from an example pack out of the search "
                + "popup, so they do not crowd your own. They stay in your library, in "
                + "collections and on the Items page."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = False


@lru_cache(maxsize=1)
def get_search_settings() -> SearchSettings:
    """Return the cached search settings."""
    return SearchSettings()

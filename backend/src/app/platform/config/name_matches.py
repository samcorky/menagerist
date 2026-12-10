from functools import lru_cache
from typing import Annotated, Final

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Scope, Tunable

# The frontend drops the oldest to stay within the same limit.
MAX_DISMISSED_MATCHES: Final = 500
_ID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


class NameMatchSettings(
    MenageristBaseSettings, group="name_matches", label="Name suggestions"
):
    """What each person has said about suggested matches for names."""

    dismissed: Annotated[
        list[Annotated[str, Field(pattern=rf"^{_ID}:{_ID}$")]],
        Field(
            default_factory=list,
            max_length=MAX_DISMISSED_MATCHES,
            title="Suggestions not to make",
            description=(
                "Matches the person turned down, each as the item a name is on and "
                + "the item it was suggested to be, so neither is suggested again."
            ),
        ),
        # Changed from an item's page, and not a deployment's to choose.
        Tunable(scope=Scope.USER, hidden=True, env_default=False),
    ]


@lru_cache(maxsize=1)
def get_name_match_settings() -> NameMatchSettings:
    """Return the cached name suggestion settings."""
    return NameMatchSettings()

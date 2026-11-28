from functools import lru_cache
from typing import Annotated, Final

from pydantic import AfterValidator, Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Scope, Tunable

# The frontend disables "Show on Home", with the reason, at the same limit.
MAX_HOME_COLLECTIONS: Final = 50
_UUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"


def _no_repeats(ids: list[str]) -> list[str]:
    """A collection is shown on Home once."""
    if len({i.lower() for i in ids}) != len(ids):
        msg = "a collection is listed more than once"
        raise ValueError(msg)
    return ids


# The totals Home shows, one string each (a setting is a flat list of strings):
# `sum:film/price` for a type's field, `avg:origin=<saved field id>`, or `count`.
# `automatic` alone, the default, lets the client pick; an empty list shows none.
MAX_HOME_TOTALS: Final = 10
AUTOMATIC_TOTALS: Final = "automatic"
_FIELD = r"(?:origin=[^\s/]{1,200}|[^\s/]{1,200}/\S{1,200})"
_TOTAL_OR_AUTOMATIC = (
    rf"^(?:count|(?:sum|avg|min|max|distinct):{_FIELD}|{AUTOMATIC_TOTALS})$"
)


def _automatic_alone(totals: list[str]) -> list[str]:
    """`automatic` stands for the whole list, so it cannot be mixed with totals."""
    if AUTOMATIC_TOTALS in totals and len(totals) > 1:
        msg = "automatic cannot be combined with other totals"
        raise ValueError(msg)
    return totals


class HomeSettings(MenageristBaseSettings, group="home", label="Home"):
    """What each person's Home shows."""

    collections: Annotated[
        list[Annotated[str, Field(pattern=_UUID)]],
        Field(
            default_factory=list,
            max_length=MAX_HOME_COLLECTIONS,
            title="Collections on Home",
            description=(
                "The collections shown on Home, by id, in the order they were added. "
                + "Changed with Show on Home on a collection's page."
            ),
        ),
        AfterValidator(_no_repeats),
        # Changed from a collection's page, and not a deployment's to choose.
        Tunable(scope=Scope.USER, hidden=True, env_default=False),
    ]
    totals: Annotated[
        list[Annotated[str, Field(pattern=_TOTAL_OR_AUTOMATIC)]],
        Field(
            default_factory=lambda: [AUTOMATIC_TOTALS],
            max_length=MAX_HOME_TOTALS,
            title="Totals on Home",
            description=(
                "The totals shown on Home, taken over every item, as "
                + "`function:type/key` or `function:origin=id` (and `count`). Empty "
                + "shows none; `automatic`, the default, picks money fields to add up "
                + "and number fields to average. Changed from the Totals block."
            ),
        ),
        AfterValidator(_automatic_alone),
        Tunable(scope=Scope.USER, hidden=True, env_default=False),
    ]


@lru_cache(maxsize=1)
def get_home_settings() -> HomeSettings:
    """Return the cached Home settings."""
    return HomeSettings()

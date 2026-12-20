from functools import lru_cache
from typing import Annotated, Final, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Scope, Tunable
from app.shared_kernel.measure_shape import (
    duplicate_measure_problem,
    measure_shape_problem,
)

# The frontend disables "Show on Home", with the reason, at the same limit.
MAX_HOME_COLLECTIONS: Final = 50
_UUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"


def _no_repeats(ids: list[str]) -> list[str]:
    """A collection is shown on Home once."""
    if len({i.lower() for i in ids}) != len(ids):
        msg = "a collection is listed more than once"
        raise ValueError(msg)
    return ids


# The totals Home shows: measures as for `POST /nodes/aggregate`, over every item.
MAX_HOME_TOTALS: Final = 10
_TEXT = Annotated[str, Field(min_length=1, max_length=200)]


class HomeTotalPlace(BaseModel):
    """A location field: a type's (`type`, `key`) or a saved field (`origin`)."""

    model_config = ConfigDict(extra="forbid")

    type: _TEXT | None = None
    key: _TEXT | None = None
    origin: _TEXT | None = None


class HomeTotal(BaseModel):
    """One total: a function over a type's field (`type`, `key`) or a saved field.

    `by` splits it by item type, by tag, or by the country, region or city of a
    location field: `of`, or the field totalled.
    """

    model_config = ConfigDict(extra="forbid")

    fn: Literal["count", "missing", "sum", "avg", "min", "max", "distinct"]
    type: _TEXT | None = None
    key: _TEXT | None = None
    origin: _TEXT | None = None
    by: Literal["type", "tag", "country", "region", "city"] | None = None
    of: HomeTotalPlace | None = None

    @model_validator(mode="after")
    def _is_a_well_formed_measure(self) -> Self:
        """Apply the one rule for what a measure looks like, as everywhere else."""
        problem = measure_shape_problem(self.model_dump(exclude_none=True), kept=True)
        if problem is not None:
            raise ValueError(problem)
        return self


class HomeTotals(BaseModel):
    """The totals on Home: the client's automatic pick, or the person's own list."""

    model_config = ConfigDict(extra="forbid")

    automatic: bool = True
    measures: Annotated[list[HomeTotal], Field(max_length=MAX_HOME_TOTALS)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _lists_each_total_once(self) -> Self:
        """A total is listed once, as in a collection's summary."""
        problem = duplicate_measure_problem(
            [m.model_dump(exclude_none=True) for m in self.measures]
        )
        if problem is not None:
            raise ValueError(problem)
        return self


# The cards on Home: a person's own totals, each over everything or one collection.
MAX_HOME_CARDS: Final = 6
MAX_CARD_TITLE: Final = 80


class HomeCard(BaseModel):
    """One card: a title, the items it looks at, and its totals (each perhaps split)."""

    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=_UUID)]
    title: Annotated[str, Field(min_length=1, max_length=MAX_CARD_TITLE)]
    collection: Annotated[str, Field(pattern=_UUID)] | None = None
    measures: Annotated[list[HomeTotal], Field(max_length=MAX_HOME_TOTALS)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _lists_each_total_once(self) -> Self:
        """A total is listed once on a card, as on Home."""
        problem = duplicate_measure_problem(
            [m.model_dump(exclude_none=True) for m in self.measures]
        )
        if problem is not None:
            raise ValueError(problem)
        return self


def _cards_are_distinct(cards: list[HomeCard]) -> list[HomeCard]:
    """Each card has its own id, so one can be named when it is changed or removed."""
    if len({card.id.lower() for card in cards}) != len(cards):
        msg = "a card is listed more than once"
        raise ValueError(msg)
    return cards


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
        HomeTotals,
        Field(
            default_factory=HomeTotals,
            title="Totals on Home",
            description=(
                "The totals shown on Home, taken over every item. While `automatic` "
                + "is true the app picks money fields to add up and number fields to "
                + "average; otherwise `measures` is the person's own list, empty for "
                + "none. Changed from the Totals block."
            ),
        ),
        Tunable(scope=Scope.USER, hidden=True, env_default=False),
    ]
    cards: Annotated[
        list[HomeCard],
        Field(
            default_factory=list,
            max_length=MAX_HOME_CARDS,
            title="Cards on Home",
            description=(
                "The person's own cards on Home, in order. Each has a title, the "
                + "collection it looks at (all items when none) and its totals, which "
                + "may be split by item type or tag. Changed from the cards on Home."
            ),
        ),
        AfterValidator(_cards_are_distinct),
        Tunable(scope=Scope.USER, hidden=True, env_default=False),
    ]
    since_summary: Annotated[
        bool,
        Field(
            title="Show what changed since my last visit",
            description=(
                "After a few hours away, Home says what was added or changed in your "
                + "items by imports, enrichment runs and the like, what is waiting for "
                + "you, and when the app has been updated. Your own edits are left out."
            ),
        ),
        Tunable(scope=Scope.USER),
    ] = True


@lru_cache(maxsize=1)
def get_home_settings() -> HomeSettings:
    """Return the cached Home settings."""
    return HomeSettings()

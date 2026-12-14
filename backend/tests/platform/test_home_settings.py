"""The collections a person shows on Home: a hidden, per-person list of ids."""

import uuid
from typing import TYPE_CHECKING, cast

import pytest

from app.modules.settings.adapters.platform.deployment_catalogue import build_catalogue
from app.modules.settings.domain.errors import InvalidSettingValueError
from app.modules.settings.domain.setting import SettingScope
from app.platform.config import HomeSettings
from app.platform.config._discovery import discover
from app.platform.config.home import MAX_HOME_COLLECTIONS

if TYPE_CHECKING:
    from app.modules.settings.adapters.platform.pydantic_settings_catalogue import (
        PydanticSettingsCatalogue,
    )

KEY = "home.collections"


def _catalogue() -> PydanticSettingsCatalogue:
    return build_catalogue(discover([HomeSettings]), {HomeSettings: HomeSettings()})


def _ids(count: int) -> list[str]:
    return [str(uuid.uuid4()) for _ in range(count)]


def test_it_is_hidden_per_person_and_empty_by_default() -> None:
    """Changed from a collection page, so it is off Preferences and has no variable."""
    descriptor = _catalogue().descriptor(KEY)

    assert descriptor.scope is SettingScope.USER
    assert descriptor.hidden
    assert descriptor.env_name is None
    assert descriptor.default == []


def test_the_environment_never_sets_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A variable of the same name is ignored: there is no deployment default."""
    monkeypatch.setenv("MENAGERIST_HOME_COLLECTIONS", f'["{uuid.uuid4()}"]')
    catalogue = _catalogue()

    assert catalogue.descriptor(KEY).default == []
    assert not catalogue.descriptor(KEY).default_from_env


def test_a_list_of_ids_up_to_the_limit_is_kept_in_order() -> None:
    """Order is the order the collections were added."""
    ids = _ids(MAX_HOME_COLLECTIONS)

    assert _catalogue().normalise(KEY, ids) == ids


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (["not-an-id"], "pattern"),
        (_ids(MAX_HOME_COLLECTIONS + 1), "at most 50"),
        ([(same := str(uuid.uuid4())), same], "more than once"),
        ([(lower := str(uuid.uuid4())), lower.upper()], "more than once"),
        ("not a list", "list"),
    ],
)
def test_a_bad_list_is_refused(value: object, reason: str) -> None:
    """Non-ids, too many and repeats are refused before anything is saved."""
    with pytest.raises(InvalidSettingValueError, match=reason):
        _catalogue().normalise(KEY, value)


TOTALS = "home.totals"
AUTOMATIC = {"automatic": True, "measures": []}


def test_totals_are_hidden_per_person_and_automatic_by_default() -> None:
    """Unset means the automatic totals, and nothing in the environment sets it."""
    descriptor = _catalogue().descriptor(TOTALS)

    assert descriptor.scope is SettingScope.USER
    assert descriptor.hidden
    assert descriptor.env_name is None
    assert descriptor.default == AUTOMATIC


def test_a_structured_value_is_kept_and_empty_means_none() -> None:
    """A person's own list is kept as given; an empty one is the choice of none."""
    own = {
        "automatic": False,
        "measures": [
            {
                "fn": "sum",
                "type": "film",
                "key": "price",
                "origin": None,
                "by": None,
                "of": None,
            },
            {
                "fn": "avg",
                "type": None,
                "key": None,
                "origin": "p1",
                "by": "type",
                "of": None,
            },
            {
                "fn": "count",
                "type": None,
                "key": None,
                "origin": None,
                "by": "country",
                "of": {"type": None, "key": None, "origin": "born"},
            },
        ],
    }

    assert _catalogue().normalise(TOTALS, own) == own
    none = {"automatic": False, "measures": []}
    assert _catalogue().normalise(TOTALS, none) == none
    assert _catalogue().normalise(TOTALS, {}) == AUTOMATIC


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ({"measures": [{"fn": "total"}]}, "Input should be"),
        ({"measures": [{"fn": "sum", "colour": "red"}]}, "Extra inputs"),
        ({"measures": [{"fn": "sum", "type": "film", "key": ""}]}, "at least 1"),
        ({"measures": [{"fn": "sum"}]}, "needs a field"),
        ({"measures": [{"fn": "sum", "type": "film"}]}, "needs both"),
        (
            {"measures": [{"fn": "sum", "origin": "p1", "key": "k", "type": "t"}]},
            "origin",
        ),
        ({"measures": [{"fn": "count"}] * 11}, "at most 10"),
        ({"measures": [{"fn": "count"}, {"fn": "count"}]}, "more than once"),
        ({"measures": [{"fn": "count", "by": "field"}]}, "Input should be"),
        (
            {"measures": [{"fn": "count", "by": "tag"}, {"fn": "count", "by": "tag"}]},
            "more than once",
        ),
        ({"automatic": "maybe"}, "boolean"),
        ({"other": 1}, "Extra inputs"),
        ("sum", "dictionary|object|valid"),
    ],
)
def test_bad_totals_are_refused(value: object, reason: str) -> None:
    """An unknown function or property, a half-named field or too many are refused."""
    with pytest.raises(InvalidSettingValueError, match=reason):
        _catalogue().normalise(TOTALS, value)


@pytest.mark.parametrize(
    "measure",
    [
        {"fn": "count"},
        {"fn": "distinct"},
        {"fn": "distinct", "type": "film", "key": "format"},
        {"fn": "sum", "origin": "p1"},
        {"fn": "sum", "type": "film"},
        {"fn": "avg", "origin": "p1", "type": "film", "key": "k"},
    ],
    ids=repr,
)
def test_home_totals_agree_with_the_shared_measure_rule(
    measure: dict[str, str],
) -> None:
    """A total Home keeps is one the aggregate would accept for its shape."""
    from app.shared_kernel.measure_shape import measure_shape_problem

    body = {"automatic": False, "measures": [measure]}

    if measure_shape_problem(measure) is None:
        assert _catalogue().normalise(TOTALS, body)
    else:
        with pytest.raises(InvalidSettingValueError):
            _catalogue().normalise(TOTALS, body)


def test_a_total_split_two_ways_is_two_totals() -> None:
    """The same figure by type and by tag are listed side by side, not as a repeat."""
    body = {
        "automatic": False,
        "measures": [
            {"fn": "count", "by": "type"},
            {"fn": "count", "by": "tag"},
            {"fn": "count"},
        ],
    }

    kept = cast(
        "dict[str, list[dict[str, object]]]", _catalogue().normalise(TOTALS, body)
    )

    assert [m["by"] for m in kept["measures"]] == ["type", "tag", None]


CARDS = "home.cards"


def _card(**changes: object) -> dict[str, object]:
    return {"id": str(uuid.uuid4()), "title": "Spend", "measures": [], **changes}


def test_cards_are_hidden_per_person_and_empty_by_default() -> None:
    """Changed from Home itself, so they are off Preferences and have no variable."""
    descriptor = _catalogue().descriptor(CARDS)

    assert descriptor.scope is SettingScope.USER
    assert descriptor.hidden
    assert descriptor.env_name is None
    assert descriptor.default == []


def test_a_card_is_kept_with_its_collection_and_split_totals() -> None:
    """A card names its items (all, or one collection) and holds its own totals."""
    shelf = str(uuid.uuid4())
    card = _card(
        collection=shelf,
        measures=[{"fn": "count", "by": "tag"}, {"fn": "sum", "origin": "p1"}],
    )

    kept = cast("list[dict[str, object]]", _catalogue().normalise(CARDS, [card]))

    assert kept[0]["collection"] == shelf
    assert [m["by"] for m in cast("list[dict[str, object]]", kept[0]["measures"])] == [
        "tag",
        None,
    ]
    plain = cast("list[dict[str, object]]", _catalogue().normalise(CARDS, [_card()]))
    assert plain[0]["collection"] is None


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ([_card(title="")], "at least 1"),
        ([_card(title="x" * 81)], "at most 80"),
        ([_card(id="nope")], "match pattern"),
        ([_card(collection="nope")], "match pattern"),
        ([_card(colour="red")], "Extra inputs"),
        ([_card(measures=[{"fn": "count"}, {"fn": "count"}])], "more than once"),
        ([_card(measures=[{"fn": "sum"}])], "needs a field"),
        ([_card() for _ in range(7)], "at most 6"),
        ("cards", "valid list|list"),
    ],
)
def test_bad_cards_are_refused(value: object, reason: str) -> None:
    """A malformed card, a seventh card or a repeated total is refused."""
    with pytest.raises(InvalidSettingValueError, match=reason):
        _catalogue().normalise(CARDS, value)


def test_two_cards_cannot_share_an_id() -> None:
    """An id names a card when it is renamed or removed."""
    one = _card()

    with pytest.raises(InvalidSettingValueError, match="more than once"):
        _catalogue().normalise(CARDS, [one, {**one, "title": "Other"}])

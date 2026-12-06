"""Telling which search result is surely the item."""

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.name_match import certain_by_name, year_of
from app.modules.enrichment.domain.provider import Candidate
from app.modules.enrichment.domain.review import FieldInfo

FIELDS = {
    "released": FieldInfo(kind=TargetKind.PARTIAL_DATE, label="Released"),
    "length": FieldInfo(kind=TargetKind.NUMBER, label="Length"),
}


def _film(
    external_id: str, title: str, *details: str, ids: tuple[str, ...] = ()
) -> Candidate:
    return Candidate(
        external_id=external_id, title=title, details=details, identifiers=ids
    )


def test_the_year_is_the_first_one_a_date_field_holds() -> None:
    """Only a date field speaks of a year."""
    assert year_of({"released": "1999-03-31", "length": 2001}, FIELDS) == "1999"
    assert year_of({"released": 1999}, FIELDS) == "1999"


def test_an_item_with_no_dated_field_has_no_year() -> None:
    """A number is not a date, and a date with no year is none."""
    assert year_of({"length": 2001}, FIELDS) is None
    assert year_of({"released": "soon"}, FIELDS) is None
    assert year_of({}, FIELDS) is None


def test_a_result_sharing_an_id_with_a_match_is_certain() -> None:
    """Another source's record the item is matched to vouches for it."""
    right = _film("a", "Matrix", ids=("imdb:tt1",))
    other = _film("b", "The Matrix Reloaded", ids=("imdb:tt2",))

    assert certain_by_name([other, right], "The Matrix", None, {"imdb:tt1"}) is right


def test_two_results_sharing_ids_are_not_certain() -> None:
    """Both vouched for, so a person has to choose."""
    first = _film("a", "One", ids=("imdb:tt1",))
    second = _film("b", "Two", ids=("imdb:tt1",))

    assert certain_by_name([first, second], "One", "1999", {"imdb:tt1"}) is None


def test_the_only_one_with_the_name_and_year_is_certain() -> None:
    """Name and year agree, and nothing else has that name."""
    right = _film("a", "The Matrix", "1999", "Sci-fi")
    other = _film("b", "The Matrix Reloaded", "2003")

    assert certain_by_name([right, other], "the matrix", "1999", set()) is right


def test_a_name_with_no_year_is_not_certain() -> None:
    """A name alone can be the wrong thing."""
    only = _film("a", "The Matrix", "1999")

    assert certain_by_name([only], "The Matrix", None, set()) is None


def test_a_year_that_differs_is_not_certain() -> None:
    """The one result is a different film of the same name."""
    remake = _film("a", "The Matrix", "2021")

    assert certain_by_name([remake], "The Matrix", "1999", set()) is None


def test_two_results_with_the_name_are_not_certain() -> None:
    """Even both saying the year, a person has to choose."""
    one = _film("a", "Dune", "1984")
    two = _film("b", "Dune", "1984")

    assert certain_by_name([one, two], "Dune", "1984", set()) is None


def test_no_results_are_not_certain() -> None:
    """There is nothing to be sure of."""
    assert certain_by_name([], "Dune", "1984", {"imdb:tt1"}) is None

"""Telling which search result is surely the item."""

from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.name_match import (
    agree_words,
    agreeing,
    certain_by_name,
    concurring,
    id_words,
    same_name,
    year_of,
)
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


def test_the_only_result_with_the_name_is_not_certain_without_a_year() -> None:
    """A name alone may be a namesake, so a person has to confirm it."""
    only = _film("a", "Dimitri Andreas", "Author")

    assert certain_by_name([only], "Dimitri Andreas", None, set()) is None
    assert certain_by_name([only], "Dimitri Andreas", None, {"wikidata:Q1"}) is None


def test_a_result_stating_a_different_id_is_not_certain() -> None:
    """The same scheme with another value is a different record."""
    namesake = _film("a", "The Matrix", "1999", ids=("imdb:tt2",))

    assert certain_by_name([namesake], "The Matrix", "1999", {"imdb:tt1"}) is None


def test_a_result_stating_ids_in_other_schemes_is_not_contradicted() -> None:
    """Only a scheme both hold can disagree."""
    right = _film("a", "The Matrix", "1999", ids=("tmdb:603",))

    assert certain_by_name([right], "The Matrix", "1999", {"imdb:tt1"}) is right


def test_two_results_with_the_name_and_no_year_are_not_certain() -> None:
    """Nothing tells them apart, so a person has to choose."""
    one = _film("a", "Heat", "1995")
    two = _film("b", "Heat", "1986")

    assert certain_by_name([one, two], "Heat", None, set()) is None


def test_a_year_that_differs_is_not_certain() -> None:
    """The one result is a different film of the same name."""
    remake = _film("a", "The Matrix", "2021")

    assert certain_by_name([remake], "The Matrix", "1999", set()) is None


def test_the_year_picks_between_results_with_the_same_name() -> None:
    """Remakes share a name; only one is of the item's year."""
    old = _film("a", "Dune", "1984")
    new = _film("b", "Dune", "2021")

    assert certain_by_name([old, new], "Dune", "2021", set()) is new


def test_a_year_only_in_a_later_line_does_not_count() -> None:
    """A summary mentioning the year is not the year the record is from."""
    sequel = _film("a", "Dune", "2024", "Follows the 2021 film")

    assert certain_by_name([sequel], "Dune", "2021", set()) is None


def test_two_results_with_the_name_and_year_are_not_certain() -> None:
    """Even both saying the year, a person has to choose."""
    one = _film("a", "Dune", "1984")
    two = _film("b", "Dune", "1984")

    assert certain_by_name([one, two], "Dune", "1984", set()) is None


def test_no_results_are_not_certain() -> None:
    """There is nothing to be sure of."""
    assert certain_by_name([], "Dune", "1984", {"imdb:tt1"}) is None


NAME = "Jennifer Runyon"


def _person(source: str, *ids: str, title: str = NAME) -> Candidate:
    return _film(f"{source}-1", title, ids=ids)


def test_two_sources_with_one_result_each_sharing_an_id_agree() -> None:
    """The IMDb id both state settles who this is."""
    tmdb = _person("tmdb", "imdb:nm0001687", "tmdb:123")
    wiki = _person("wiki", "imdb:nm0001687", "wikidata:Q1")

    agreement = agreeing(NAME, {"tmdb": [tmdb], "wikidata": [wiki], "viaf": []})

    assert agreement is not None
    assert agreement.candidates == {"tmdb": tmdb, "wikidata": wiki}
    assert agreement.identifier == "imdb:nm0001687"


def test_a_source_with_several_results_does_not_agree() -> None:
    """A person has to choose among them."""
    one = _person("tmdb", "imdb:nm1")
    found = {
        "tmdb": [one, _person("tmdb", "imdb:nm2")],
        "wiki": [_person("w", "imdb:nm1")],
    }

    assert agreeing(NAME, found) is None


def test_a_result_named_otherwise_does_not_agree() -> None:
    """Exactly the item's name, bar case, accents and punctuation."""
    found = {
        "tmdb": [_person("tmdb", "imdb:nm1", title="Jennifer Runyon Jr")],
        "wiki": [_person("wiki", "imdb:nm1")],
    }

    assert agreeing(NAME, found) is None


def test_results_with_no_shared_id_do_not_agree() -> None:
    """One result each, named alike, is still two namesakes until an id ties them."""
    found = {"tmdb": [_person("tmdb", "imdb:nm1")], "wiki": [_person("wiki", "viaf:9")]}

    assert agreeing(NAME, found) is None


def test_results_whose_ids_disagree_do_not_agree() -> None:
    """Two share one id but state different ids in another scheme."""
    found = {
        "tmdb": [_person("tmdb", "imdb:nm1", "viaf:1")],
        "wiki": [_person("wiki", "imdb:nm1", "viaf:2")],
    }

    assert agreeing(NAME, found) is None


def test_only_the_sources_that_share_an_id_are_in_the_agreement() -> None:
    """A third source's lone result with nothing in common is left out."""
    found = {
        "tmdb": [_person("tmdb", "imdb:nm1")],
        "wiki": [_person("wiki", "imdb:nm1")],
        "viaf": [_person("viaf", "viaf:7")],
    }

    agreement = agreeing(NAME, found)

    assert agreement is not None
    assert agreement.candidates.keys() == {"tmdb", "wiki"}


def test_a_name_is_compared_without_case_accents_or_punctuation() -> None:
    """And never matches when there is nothing left of it."""
    assert same_name("JENNIFER  RUNYÓN.", NAME)
    assert not same_name("...", "!!")
    assert not same_name("Jennifer Runyan", NAME)


def test_an_id_is_worded_as_a_collector_knows_its_scheme() -> None:
    """A scheme with no known name is shown in capitals."""
    assert id_words("imdb:nm0001687") == "IMDb nm0001687"
    assert id_words("discogs:42") == "DISCOGS 42"


def test_two_pairs_agreeing_on_two_people_agree_on_nothing() -> None:
    """Whether they name the same scheme or not."""
    same = {
        "a": [_person("a", "imdb:nm1")],
        "b": [_person("b", "imdb:nm1")],
        "c": [_person("c", "imdb:nm2")],
        "d": [_person("d", "imdb:nm2")],
    }
    apart = {**same, "c": [_person("c", "viaf:9")], "d": [_person("d", "viaf:9")]}

    assert agreeing(NAME, same) is None
    assert agreeing(NAME, apart) is None


def test_results_joined_through_different_ids_are_one_group() -> None:
    """A and B share an IMDb id, B and C a VIAF one: all three agree."""
    found = {
        "a": [_person("a", "imdb:nm1")],
        "b": [_person("b", "imdb:nm1", "viaf:9")],
        "c": [_person("c", "viaf:9")],
    }

    agreement = agreeing(NAME, found)

    assert agreement is not None
    assert agreement.candidates.keys() == {"a", "b", "c"}


def test_records_at_two_sources_sharing_an_id_back_each_other() -> None:
    """Among several possible matches; the one that shares nothing is not backed."""
    found = {
        "tmdb": [_film("t1", "Frank", ids=("imdb:nm1",)), _film("t2", "Frank")],
        "wiki": [_film("w1", "Frank", ids=("imdb:nm1", "viaf:9"))],
        "books": [_film("b1", "Frank", ids=("viaf:9",))],
    }

    assert concurring(found) == {
        ("tmdb", "t1"): (("wiki",), "imdb:nm1"),
        ("wiki", "w1"): (("tmdb", "books"), "imdb:nm1"),
        ("books", "b1"): (("wiki",), "viaf:9"),
    }


def test_records_that_contradict_each_other_do_not_back_each_other() -> None:
    """A shared VIAF id is not enough beside two different IMDb ids."""
    found = {
        "tmdb": [_film("t1", "Frank", ids=("imdb:nm1", "viaf:9"))],
        "wiki": [_film("w1", "Frank", ids=("imdb:nm2", "viaf:9"))],
    }

    assert concurring(found) == {}


def test_two_records_at_the_same_source_do_not_back_each_other() -> None:
    """Only another source counts."""
    found = {
        "tmdb": [
            _film("t1", "A", ids=("imdb:nm1",)),
            _film("t2", "B", ids=("imdb:nm1",)),
        ]
    }

    assert concurring(found) == {}


def test_what_agrees_is_worded_for_one_source_or_several() -> None:
    """The verb agrees with the number of sources."""
    assert agree_words(["Wikidata"], "imdb:nm1") == "Wikidata agrees: IMDb nm1"
    assert agree_words(["TMDB", "VIAF", "Wikidata"], "viaf:9") == (
        "TMDB, VIAF and Wikidata agree: VIAF 9"
    )


def test_a_source_with_two_records_backing_one_is_named_once() -> None:
    """Both share the id; the source is still one source."""
    found = {
        "tmdb": [_film("t1", "Frank", ids=("imdb:nm1",))],
        "wiki": [
            _film("w1", "Frank", ids=("imdb:nm1",)),
            _film("w2", "Frank", ids=("imdb:nm1",)),
        ],
    }

    assert concurring(found)["tmdb", "t1"] == (("wiki",), "imdb:nm1")

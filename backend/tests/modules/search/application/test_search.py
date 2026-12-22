"""Searching every source and ranking across kinds."""

from uuid import uuid7

import pytest

from app.modules.search.adapters.persistence.in_memory_search_source import (
    InMemorySearchSource,
)
from app.modules.search.application.search import MAX_CANDIDATES, Search, SearchQuery
from app.modules.search.domain.search_hit import SearchHit, SearchKind
from app.shared_kernel.access_guard import DenyAllAccessGuard, InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError, NotFoundError
from app.shared_kernel.text import ELSEWHERE, FUZZY

MEMBER = Actor(id=uuid7(), roles=frozenset({"member"}))


def hit(kind: SearchKind, title: str, description: str | None = None) -> SearchHit:
    """A candidate of the given kind."""
    return SearchHit(kind=kind, ref=title, title=title, description=description)


def search(*sources: InMemorySearchSource) -> Search:
    """A search over the given sources that lets everyone in."""
    return Search(sources, InMemoryAccessGuard())


async def test_the_best_match_leads_whichever_kind_it_is_in() -> None:
    """A perfect match in a small kind outranks a weak one in a large kind."""
    items = InMemorySearchSource(
        SearchKind.ITEM,
        [hit(SearchKind.ITEM, "Telefilm"), hit(SearchKind.ITEM, "Filmography")],
    )
    types = InMemorySearchSource(
        SearchKind.ITEM_TYPE, [hit(SearchKind.ITEM_TYPE, "Film")]
    )
    outcome = await search(items, types).handle(SearchQuery(q="film"), MEMBER)
    assert [h.title for h in outcome.hits] == ["Film", "Filmography", "Telefilm"]
    assert outcome.hits[0].score > outcome.hits[1].score > outcome.hits[2].score


async def test_ties_fall_back_to_the_kind_order_then_the_title() -> None:
    """Equal scores are ordered by kind, then title."""
    settings = InMemorySearchSource(
        SearchKind.SETTING, [hit(SearchKind.SETTING, "Film b")]
    )
    items = InMemorySearchSource(
        SearchKind.ITEM,
        [hit(SearchKind.ITEM, "Film z"), hit(SearchKind.ITEM, "Film a")],
    )
    outcome = await search(settings, items).handle(SearchQuery(q="film"), MEMBER)
    assert [h.title for h in outcome.hits] == ["Film a", "Film z", "Film b"]


async def test_new_kinds_tie_after_item_types_and_before_settings() -> None:
    """A person's equal match never outranks library content, and settings come last."""
    order = [
        SearchKind.ITEM,
        SearchKind.COLLECTION,
        SearchKind.ITEM_TYPE,
        SearchKind.SAVED_FIELD,
        SearchKind.EXAMPLE_PACK,
        SearchKind.USER,
        SearchKind.SETTING,
        SearchKind.SCHEDULED_TASK,
    ]
    sources = [
        InMemorySearchSource(kind, [hit(kind, f"Film {kind.value}")])
        for kind in reversed(order)
    ]

    outcome = await search(*sources).handle(SearchQuery(q="film"), MEMBER)

    assert [h.kind for h in outcome.hits] == order


async def test_a_match_on_neither_title_nor_description_still_counts() -> None:
    """A source may match on something the search cannot see."""
    items = InMemorySearchSource(SearchKind.ITEM, [hit(SearchKind.ITEM, "Dune")])
    outcome = await search(items).handle(SearchQuery(q="arrakis"), MEMBER)
    assert [h.score for h in outcome.hits] == [ELSEWHERE]


async def test_each_kind_is_limited_after_ranking_and_asked_for_extra() -> None:
    """Each source over-fetches, then only the best are kept."""
    items = InMemorySearchSource(
        SearchKind.ITEM,
        [hit(SearchKind.ITEM, f"x film {n}") for n in range(8)]
        + [hit(SearchKind.ITEM, "Film")],
    )
    outcome = await search(items).handle(SearchQuery(q="film", limit=2), MEMBER)
    assert outcome.hits[0].title == "Film"
    assert len(outcome.hits) == 2
    assert items.asked == [("film", 10)]


async def test_candidates_asked_for_are_capped() -> None:
    """The over-fetch has a ceiling."""
    items = InMemorySearchSource(SearchKind.ITEM)
    await search(items).handle(SearchQuery(q="film", limit=20), MEMBER)
    assert items.asked == [("film", MAX_CANDIDATES)]


async def test_a_kind_the_actor_may_not_see_is_left_out_silently() -> None:
    """A refusal drops the kind without a failure."""
    settings = InMemorySearchSource(
        SearchKind.SETTING, [hit(SearchKind.SETTING, "Film")], forbidden=True
    )
    items = InMemorySearchSource(SearchKind.ITEM, [hit(SearchKind.ITEM, "Film")])
    outcome = await search(settings, items).handle(SearchQuery(q="film"), MEMBER)
    assert [h.kind for h in outcome.hits] == [SearchKind.ITEM]
    assert outcome.failed == []


async def test_a_broken_source_is_reported_and_the_others_still_answer() -> None:
    """A broken source is named while the rest answer."""
    items = InMemorySearchSource(SearchKind.ITEM, broken=True)
    types = InMemorySearchSource(
        SearchKind.ITEM_TYPE, [hit(SearchKind.ITEM_TYPE, "Film")]
    )
    outcome = await search(items, types).handle(SearchQuery(q="film"), MEMBER)
    assert outcome.failed == [SearchKind.ITEM]
    assert [h.kind for h in outcome.hits] == [SearchKind.ITEM_TYPE]


async def test_someone_who_is_not_signed_in_is_refused_before_any_source_is_asked() -> (
    None
):
    """The guard runs before any source."""
    items = InMemorySearchSource(SearchKind.ITEM)
    with pytest.raises(ForbiddenError):
        await Search([items], DenyAllAccessGuard()).handle(SearchQuery(q="x"), MEMBER)
    assert items.asked == []


async def test_blank_text_finds_nothing_and_asks_no_one() -> None:
    """Blank text is answered without asking a source."""
    items = InMemorySearchSource(SearchKind.ITEM, [hit(SearchKind.ITEM, "Film")])
    outcome = await search(items).handle(SearchQuery(q="   "), MEMBER)
    assert outcome.hits == []
    assert items.asked == []


async def test_an_item_in_the_collection_beats_the_same_match_outside_it() -> None:
    """The collection bonus lifts a hit above an equal one elsewhere."""
    inside = SearchHit(kind=SearchKind.ITEM, ref="in", title="Film", in_collection=True)
    outside = SearchHit(kind=SearchKind.ITEM, ref="out", title="Film")
    items = InMemorySearchSource(SearchKind.ITEM, [outside, inside])
    outcome = await search(items).handle(SearchQuery(q="film"), MEMBER)
    assert [h.ref for h in outcome.hits] == ["in", "out"]
    assert outcome.hits[0].in_collection
    assert outcome.hits[0].score > outcome.hits[1].score


async def test_a_favourite_beats_the_same_match_that_is_not_one() -> None:
    """The favourite bonus lifts a hit above an equal one, whatever the id order."""
    plain = SearchHit(kind=SearchKind.COLLECTION, ref="a", title="Films")
    liked = SearchHit(
        kind=SearchKind.COLLECTION, ref="b", title="Films", favourite=True
    )
    collections = InMemorySearchSource(SearchKind.COLLECTION, [plain, liked])
    outcome = await search(collections).handle(SearchQuery(q="films"), MEMBER)
    assert [h.ref for h in outcome.hits] == ["b", "a"]
    assert outcome.hits[0].favourite


async def test_a_favourite_does_not_beat_a_clearly_better_match() -> None:
    """An exact title is still above a favourite that only contains the words."""
    exact = SearchHit(kind=SearchKind.ITEM, ref="exact", title="Film")
    liked = SearchHit(
        kind=SearchKind.ITEM, ref="liked", title="The long film", favourite=True
    )
    items = InMemorySearchSource(SearchKind.ITEM, [liked, exact])
    outcome = await search(items).handle(SearchQuery(q="film"), MEMBER)
    assert [h.ref for h in outcome.hits] == ["exact", "liked"]


async def test_both_bonuses_still_lose_to_a_better_kind_of_match() -> None:
    """Both bonuses together stay under the gap between two kinds of match."""
    both = SearchHit(
        kind=SearchKind.ITEM,
        ref="both",
        title="The long film",
        in_collection=True,
        favourite=True,
    )
    prefix = SearchHit(kind=SearchKind.ITEM, ref="prefix", title="Film noir")
    items = InMemorySearchSource(SearchKind.ITEM, [both, prefix])
    outcome = await search(items).handle(SearchQuery(q="film"), MEMBER)
    assert [h.ref for h in outcome.hits] == ["prefix", "both"]


async def test_the_collection_reaches_every_source() -> None:
    """Each source is told which collection was asked about."""
    items = InMemorySearchSource(SearchKind.ITEM)
    types = InMemorySearchSource(SearchKind.ITEM_TYPE)
    await search(items, types).handle(
        SearchQuery(q="film", collection="watchlist"), MEMBER
    )
    assert items.collections_asked == ["watchlist"]
    assert types.collections_asked == ["watchlist"]


async def test_an_unknown_collection_fails_the_search_instead_of_one_kind() -> None:
    """A collection nobody can see is a 404, not a quiet `failed` entry."""
    items = InMemorySearchSource(SearchKind.ITEM, unknown_collection=True)
    with pytest.raises(NotFoundError):
        await search(items).handle(SearchQuery(q="film", collection="nope"), MEMBER)


async def test_a_title_with_a_typo_ranks_as_a_close_match() -> None:
    """A title a typo away scores above a source's match on something unseen."""
    items = InMemorySearchSource(SearchKind.ITEM, [hit(SearchKind.ITEM, "The Hobbit")])
    unseen = InMemorySearchSource(SearchKind.SETTING, [hit(SearchKind.SETTING, "x")])
    outcome = await search(items, unseen).handle(SearchQuery(q="hobit"), MEMBER)
    assert [(h.title, h.score) for h in outcome.hits] == [
        ("The Hobbit", FUZZY),
        ("x", ELSEWHERE),
    ]

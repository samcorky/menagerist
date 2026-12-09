"""One contract for how sources meet: any id two of them state, of any scheme.

Sources stay apart and meet only through the ids they state, so the rule is the same
for every scheme: an id a source states is found at any source holding it, and two
sources that share none meet through a third that states an id of each.
"""

import pytest

from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.ask_by_ids import Target, ask_all
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind

SCHEMES = [
    "imdb",
    "wikidata",
    "tmdbperson",
    "tmdbmovie",
    "tmdbtv",
    "olauthor",
    "mbartist",
    "viaf",
    "isni",
    "discogsartist",
    "discogsmaster",
    "isbn",
    "barcode",
]


def _source(key: str, record: str, ids: tuple[str, ...]) -> InMemoryEnrichmentProvider:
    info = ProviderInfo(
        key=key, label=key.title(), kinds=(RecordKind(key="thing", label="Things"),)
    )
    source = InMemoryEnrichmentProvider(info, {"thing": {record: (record, {})}})
    source.identifiers[record] = ids
    return source


def _ids(answer: object) -> list[str]:
    assert isinstance(answer, list)
    return [candidate.external_id for candidate in answer]


@pytest.mark.parametrize("scheme", SCHEMES)
async def test_an_id_a_record_states_finds_it_whatever_the_scheme(scheme: str) -> None:
    """A source holding the id answers with its record."""
    here = _source("here", "r1", (f"{scheme}:1",))

    answers = await ask_all([Target(provider=here, kind="thing")], {f"{scheme}:1"})

    assert _ids(answers["here"]) == ["r1"]


@pytest.mark.parametrize("scheme", SCHEMES)
async def test_an_id_that_differs_does_not_find_the_record(scheme: str) -> None:
    """The same scheme with another value is another record."""
    here = _source("here", "r1", (f"{scheme}:1",))

    answers = await ask_all([Target(provider=here, kind="thing")], {f"{scheme}:2"})

    assert _ids(answers["here"]) == []


@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("other", ["wikidata", "viaf"])
async def test_two_sources_sharing_nothing_meet_through_a_third(
    scheme: str, other: str
) -> None:
    """A bridge states an id of each, so the second round reaches the far source."""
    if scheme == other:
        pytest.skip("the same scheme would be shared directly")
    far = _source("far", "r1", (f"{other}:9",))
    bridge = _source("bridge", "r2", (f"{scheme}:1", f"{other}:9"))

    answers = await ask_all(
        [Target(provider=far, kind="thing"), Target(provider=bridge, kind="thing")],
        {f"{scheme}:1"},
    )

    assert _ids(answers["bridge"]) == ["r2"]
    assert _ids(answers["far"]) == ["r1"]


async def test_several_records_holding_an_id_teach_nothing_to_the_next_round() -> None:
    """Which record is meant is for a person, so their ids are not passed on."""
    info = ProviderInfo(
        key="first", label="First", kinds=(RecordKind(key="thing", label="Things"),)
    )
    first = InMemoryEnrichmentProvider(
        info, {"thing": {"r1": ("r1", {}), "r2": ("r2", {})}}
    )
    first.identifiers.update({"r1": ("viaf:1", "isni:7"), "r2": ("viaf:1", "isni:8")})
    far = _source("far", "r3", ("isni:7",))

    answers = await ask_all(
        [Target(provider=first, kind="thing"), Target(provider=far, kind="thing")],
        {"viaf:1"},
    )

    assert sorted(_ids(answers["first"])) == ["r1", "r2"]
    assert _ids(answers["far"]) == []

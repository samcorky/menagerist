"""The Wikidata provider, over recorded responses (no network).

Fixtures in `fixtures/wikidata/` were taken from the live API on 2026-12-04 and trimmed
to what the provider reads (Wikidata's data is CC0):

- `search_people.json`: action=query&list=search for "val kilmer
  haswbstatement:P31=Q5", the titles only
- `person.json`: wbgetentities for Q191084, with labels, description, aliases and the
  claims used
- `labels.json`: wbgetentities for the birthplace and occupations, labels only
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.enrichment.adapters.providers.wikidata_provider import WikidataProvider
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.outbound_http import (
    InMemoryOutboundHttp,
    OutboundFailure,
    OutboundHttpError,
    OutboundResponse,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).parent / "fixtures" / "wikidata"
API = "https://www.wikidata.org/w/api.php"
KILMER = "Q191084"


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((FIXTURES / name).read_bytes())
    return loaded


class Wikidata(InMemoryOutboundHttp):
    """Answers the one API address by what each request asks for."""

    def __init__(self, **entities: dict[str, Any]) -> None:
        super().__init__()
        labels = _load("labels.json")["entities"]
        self.entities = {**_load("person.json")["entities"], **labels, **entities}
        self.found = [
            row["title"] for row in _load("search_people.json")["query"]["search"]
        ]

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        max_bytes: int | None = None,
        admin_configured: bool = False,
    ) -> OutboundResponse:
        """Reply by the action and ids asked for."""
        asked = dict(params or {})
        if asked.get("action") == "query":
            body: dict[str, Any] = {
                "query": {"search": [{"title": t} for t in self.found]}
            }
        else:
            wanted = str(asked.get("ids", "")).split("|")
            body = {
                "entities": {
                    i: self.entities.get(i, {"id": i, "missing": ""}) for i in wanted
                }
            }
        self.reply(
            url, OutboundResponse(url=url, status=200, body=json.dumps(body).encode())
        )
        return await super().get(
            url, headers=headers, params=params, max_bytes=max_bytes
        )


def test_it_describes_itself_as_a_key_free_source_of_people() -> None:
    """The key names its settings group, `enrichment_wikidata`."""
    info = WikidataProvider(Wikidata()).info

    assert (info.key, info.label, info.needs_api_key) == ("wikidata", "Wikidata", False)
    assert [kind.key for kind in info.kinds] == ["person"]
    assert WikidataProvider(Wikidata()).has_api_key is False


async def test_a_name_searches_people_only() -> None:
    """The source filters to humans, so an episode about someone is never offered."""
    http = Wikidata()

    found = await WikidataProvider(http).search(
        "person", "Val Kilmer", limit=5, offset=2
    )

    asked = http.requests[0].params
    assert asked["srsearch"] == "Val Kilmer haswbstatement:P31=Q5"
    assert (asked["srlimit"], asked["sroffset"]) == (5, 2)
    first = found[0]
    assert (first.external_id, first.title) == (KILMER, "Val Kilmer")
    assert first.details[0].startswith("American actor")
    assert first.details[1] == "born 1959, died 2025"
    assert first.url == f"https://www.wikidata.org/wiki/{KILMER}"
    assert "imdb:nm0000174" in first.identifiers
    assert f"wikidata:{KILMER}" in first.identifiers
    # A result with no record behind it is left out.
    assert [c.external_id for c in found] == [KILMER]


@pytest.mark.parametrize(
    ("typed", "statement"),
    [
        ("nm0000174", "haswbstatement:P345=nm0000174"),
        ("https://www.imdb.com/name/nm0000174/", "haswbstatement:P345=nm0000174"),
    ],
)
async def test_an_imdb_id_or_link_looks_the_person_up_by_it(
    typed: str, statement: str
) -> None:
    """A shared id finds the one record, with no guessing by name."""
    http = Wikidata()

    await WikidataProvider(http).search("person", typed)

    assert http.requests[0].params["srsearch"] == f"{statement} haswbstatement:P31=Q5"


async def test_a_wikidata_id_is_read_directly() -> None:
    """Pasting the id or its address needs no search."""
    http = Wikidata()

    found = await WikidataProvider(http).search(
        "person", f"https://www.wikidata.org/wiki/{KILMER}"
    )

    assert [c.external_id for c in found] == [KILMER]
    assert http.requests[0].params["action"] == "wbgetentities"


async def test_typed_search_operators_are_not_passed_on() -> None:
    """What a person types is words, not the search engine's own commands."""
    http = Wikidata()

    await WikidataProvider(http).search("person", 'haswbstatement:P31=Q11424 "x"')

    assert http.requests[0].params["srsearch"] == (
        "haswbstatement P31 Q11424 x haswbstatement:P31=Q5"
    )


async def test_blank_text_and_an_empty_result_ask_for_no_records() -> None:
    """Nothing typed asks nothing; nothing found needs no second call."""
    http = Wikidata()
    http.found = []

    assert await WikidataProvider(http).search("person", "  ") == []
    assert await WikidataProvider(http).search("person", "zzz") == []
    assert len(http.requests) == 1


async def test_a_person_is_fetched_with_dates_places_and_shared_ids() -> None:
    """References are named, and dates keep the precision the source gives."""
    record = await WikidataProvider(Wikidata()).fetch("person", KILMER)

    assert record.external_id == KILMER
    assert record.fields["name"] == "Val Kilmer"
    assert record.fields["birth_date"] == "1959-12-31"
    assert record.fields["death_date"] == "2025-04-01"
    assert record.fields["birth_place"] == "Los Angeles"
    assert record.fields["occupations"] == ["film actor", "voice actor"]
    assert record.fields["also_known_as"][0] == "Val Edward Kilmer"
    assert record.fields["imdb_id"] == "nm0000174"
    assert record.fields["tmdb_id"] == "5576"
    assert record.fields["open_library_ids"] == ["OL3643492A", "OL12265161A"]
    assert set(record.identifiers) == {"imdb:nm0000174", f"wikidata:{KILMER}"}


def _dated(
    precision: int, time: str = "+1959-12-31T00:00:00Z", rank: str = "normal"
) -> dict[str, Any]:
    value = {"time": time, "precision": precision}
    return {
        "rank": rank,
        "mainsnak": {"snaktype": "value", "datavalue": {"value": value}},
    }


def _person(**claims: list[dict[str, Any]]) -> dict[str, Any]:
    human = {"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}
    return {
        "id": "Q42",
        "labels": {"en": {"value": "Someone"}},
        "claims": {"P31": [human], **claims},
    }


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ([_dated(9)], "1959"),
        ([_dated(10)], "1959-12"),
        ([_dated(7)], None),
        ([_dated(11, "-0100-01-01T00:00:00Z")], None),
        ([_dated(11, rank="deprecated")], None),
        ([_dated(9), _dated(11, "+1960-01-02T00:00:00Z", "preferred")], "1960-01-02"),
        ([{"rank": "normal", "mainsnak": {"snaktype": "somevalue"}}], None),
    ],
)
async def test_a_date_is_given_as_precisely_as_the_source_knows_it(
    claims: list[dict[str, Any]], expected: str | None
) -> None:
    """No day it did not state; a preferred statement wins, a withdrawn one never."""
    http = Wikidata(Q42=_person(P569=claims))

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_date"] == expected


async def test_a_sparse_record_leaves_fields_empty_and_asks_for_no_labels() -> None:
    """Nothing referred to means no second request."""
    http = Wikidata(Q42=_person())

    record = await WikidataProvider(http).fetch("person", "Q42")

    assert record.fields["birth_place"] is None
    assert record.fields["occupations"] == []
    assert record.fields["description"] is None
    assert len(http.requests) == 1


@pytest.mark.parametrize("external_id", ["Q999999", "nm0000174", "Q65"])
async def test_a_missing_record_or_one_that_is_not_a_person_is_not_found(
    external_id: str,
) -> None:
    """A bad id is never sent, and a city is not a person."""
    with pytest.raises(NotFoundError):
        await WikidataProvider(Wikidata()).fetch("person", external_id)


async def test_a_records_page_shows_the_person() -> None:
    """The description is its summary; links to works come with films and books."""
    page = await WikidataProvider(Wikidata()).record("person", KILMER)

    assert page.record.external_id == KILMER
    assert page.summary is not None
    assert page.related == ()


async def test_it_offers_no_pictures() -> None:
    """Its pictures live elsewhere under licences of their own."""
    with pytest.raises(NotFoundError):
        await WikidataProvider(Wikidata()).image("anything")


async def test_an_unknown_kind_is_refused() -> None:
    """Only people so far."""
    with pytest.raises(UnknownRecordKindError):
        await WikidataProvider(Wikidata()).search("film", "x")


@pytest.mark.parametrize(
    "reply",
    [
        OutboundHttpError(OutboundFailure.TIMEOUT),
        OutboundResponse(url=API, status=429, body=b""),
        OutboundResponse(url=API, status=200, body=b"not json"),
    ],
)
async def test_a_failed_or_unreadable_reply_is_the_source_being_unavailable(
    reply: OutboundHttpError | OutboundResponse,
) -> None:
    """The person is told to try again, and the failure is recorded."""
    http = InMemoryOutboundHttp()
    http.reply(API, reply)

    with pytest.raises(ProviderUnavailableError):
        await WikidataProvider(http).fetch("person", KILMER)


async def test_it_asks_wikidata_to_refuse_it_when_its_servers_lag() -> None:
    """Their advice for the action API, so a busy cluster is left alone."""
    http = Wikidata()

    await WikidataProvider(http).fetch("person", KILMER)

    assert {request.params["maxlag"] for request in http.requests} == {5}


@pytest.mark.parametrize(
    ("code", "failure"),
    [
        ("maxlag", SourceFailure.RATE_LIMITED),
        ("ratelimited", SourceFailure.RATE_LIMITED),
        ("internal_api_error_DBQueryError", SourceFailure.UNREADABLE),
    ],
)
async def test_an_error_inside_a_good_reply_is_not_a_missing_person(
    code: str, failure: SourceFailure
) -> None:
    """The API reports errors with a 200, which never means nothing is there."""
    body = json.dumps({"error": {"code": code, "info": "..."}}).encode()
    http = InMemoryOutboundHttp()
    http.reply(API, OutboundResponse(url=API, status=200, body=body))

    with pytest.raises(ProviderUnavailableError) as raised:
        await WikidataProvider(http).fetch("person", KILMER)

    assert raised.value.failure is failure


@pytest.mark.parametrize(
    ("status", "body"),
    [(429, b""), (200, b'{"error": {"code": "maxlag"}}')],
    ids=["refused", "lagging"],
)
async def test_a_refusal_carries_how_long_to_wait(status: int, body: bytes) -> None:
    """Whether the status says so or the reply does."""
    http = InMemoryOutboundHttp()
    http.reply(
        API,
        OutboundResponse(
            url=API, status=status, headers={"retry-after": "5"}, body=body
        ),
    )

    with pytest.raises(ProviderUnavailableError) as caught:
        await WikidataProvider(http).fetch("person", KILMER)

    assert caught.value.retry_after == 5

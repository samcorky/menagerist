"""The VIAF provider, over recorded responses (no network).

Fixtures in `fixtures/viaf/` were taken from the live service on 2026-12-10 with
`Accept: application/json` and trimmed to what the provider reads (VIAF's data is
ODC-By):

- `tolkien.json`: `GET /viaf/95218067`, the whole cluster for J.R.R. Tolkien
- `search_pixar.json`: `/viaf/search` for `local.personalNames` or
  `local.corporateNames`
  "pixar", `recordSchema=BriefVIAF`, `sortKeys=holdingscount`, the first three of 34
"""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from app.modules.enrichment.adapters.providers import viaf_provider, viaf_records
from app.modules.enrichment.adapters.providers.viaf_provider import ViafProvider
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

FIXTURES = Path(__file__).parent / "fixtures" / "viaf"
BASE = "https://viaf.org"
SEARCH = f"{BASE}/viaf/search"
TOLKIEN = "95218067"


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((FIXTURES / name).read_bytes())
    return loaded


def _answer(
    http: InMemoryOutboundHttp, url: str, body: object, status: int = 200
) -> None:
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()
    http.reply(url, OutboundResponse(url=url, status=status, body=payload))


def _provider(**answers: object) -> tuple[ViafProvider, InMemoryOutboundHttp]:
    http = InMemoryOutboundHttp()
    _answer(http, f"{BASE}/viaf/{TOLKIEN}", _load("tolkien.json"))
    _answer(http, SEARCH, _load("search_pixar.json"))
    for url, body in answers.items():
        _answer(http, url, body)
    return ViafProvider(http), http


def test_it_describes_itself_as_a_key_free_source() -> None:
    """The key names its settings group, `enrichment_viaf`."""
    provider, _ = _provider()

    info = provider.info

    assert (info.key, info.label, info.needs_api_key) == ("viaf", "VIAF", False)
    assert [(k.key, k.label) for k in info.kinds] == [
        ("person", "People"),
        ("organisation", "Organisations"),
    ]
    assert provider.has_api_key is False
    assert info.pictures_saveable is False
    assert info.attribution
    assert "ODC-By" in info.attribution


@pytest.mark.parametrize(
    ("kind", "index"),
    [("person", "local.personalNames"), ("organisation", "local.corporateNames")],
)
async def test_a_name_searches_the_names_index_of_its_kind(
    kind: str, index: str
) -> None:
    """A kind asks its own names-only index, in VIAF's lighter form, best held first."""
    provider, http = _provider()

    await provider.search(kind, 'Pixar "x"', limit=3, offset=4)

    request = http.requests[0]
    assert request.url == SEARCH
    assert request.headers == {"Accept": "application/json"}
    assert request.params == {
        "query": f'{index} all "Pixar x"',
        "recordSchema": "BriefVIAF",
        "sortKeys": "holdingscount",
        "maximumRecords": 3,
        "startRecord": 5,
    }


async def test_a_name_with_every_word_comes_before_one_that_only_mentions_them() -> (
    None
):
    """VIAF ranks by holdings and matches words anywhere, so the order is fixed here.

    Walt Disney is more widely held, but only Pixar's own headings hold the word.
    """
    provider, _ = _provider()

    found = await provider.search("organisation", "Pixar")

    assert [(c.external_id, c.title, c.details) for c in found] == [
        ("154056027", "Pixar firma", ("Organisation",)),
        ("125399337", "Walt Disney company", ("Organisation",)),
    ]
    assert found[0].url == f"{BASE}/en/viaf/154056027"
    assert found[0].identifiers == ("viaf:154056027",)


async def test_words_are_matched_without_regard_to_case_or_accents() -> None:
    """A heading in its own accents still holds the words typed without them."""
    body = _load("search_pixar.json")
    records = body["searchRetrieveResponse"]["records"]["record"]
    records[2]["recordData"]["v:VIAFCluster"]["v:mainHeadings"]["v:data"] = [
        {"v:text": "Pixar, Émile"}
    ]
    provider, _ = _provider(**{SEARCH: body})

    found = await provider.search("person", "EMILE pixar")

    assert found[0].external_id == "59246335"


async def test_a_kind_offers_only_its_own_names() -> None:
    """A search for people leaves out an organisation the index let through."""
    provider, _ = _provider()

    people = await provider.search("person", "Pixar")

    assert [(c.external_id, c.details) for c in people] == [
        ("59246335", ("Person", "1957-"))
    ]


async def test_a_place_or_a_title_is_not_offered() -> None:
    """Only a person's or an organisation's name is a record of this kind."""
    body = _load("search_pixar.json")
    records = body["searchRetrieveResponse"]["records"]["record"]
    records[1]["recordData"]["v:VIAFCluster"]["v:nameType"]["content"] = "Geographic"
    records[2]["recordData"]["v:VIAFCluster"]["v:nameType"]["content"] = (
        "UniformTitleWork"
    )
    provider, _ = _provider(**{SEARCH: body})

    found = await provider.search("organisation", "pixar")

    assert [c.external_id for c in found] == ["125399337"]


async def test_nothing_found_and_blank_text_give_nothing() -> None:
    """An empty answer is an empty list, and nothing typed asks nothing."""
    empty = {"searchRetrieveResponse": {"numberOfRecords": {"content": 0}}}
    provider, http = _provider(**{SEARCH: empty})

    assert await provider.search("person", "zzz") == []
    assert await provider.search("person", "  ") == []
    assert await provider.search("person", '"\\"') == []
    assert len(http.requests) == 1


@pytest.mark.parametrize(
    "typed",
    [
        TOLKIEN,
        f"https://viaf.org/viaf/{TOLKIEN}",
        f"https://viaf.org/en/viaf/{TOLKIEN}/",
    ],
)
async def test_a_viaf_number_or_link_reads_that_cluster(typed: str) -> None:
    """Pasting the number or the address needs no search."""
    provider, http = _provider()

    found = await provider.search("person", typed)

    assert [(c.external_id, c.title) for c in found] == [(TOLKIEN, "J.R.R. Tolkien")]
    assert http.requests[0].url == f"{BASE}/viaf/{TOLKIEN}"
    assert found[0].details == ("Person", "1892-1973")


async def test_a_number_nobody_has_finds_nothing() -> None:
    """VIAF answers an unknown number with a 404, which is nothing, not a failure."""
    provider, http = _provider()
    _answer(http, f"{BASE}/viaf/1", b"Not Found", status=404)

    assert await provider.search("person", "1") == []


@pytest.mark.parametrize(
    ("typed", "lookup"),
    [
        ("Q892", "WKP%7CQ892"),
        ("https://www.wikidata.org/wiki/Q892", "WKP%7CQ892"),
        ("0000 0001 2144 1970", "ISNI%7C0000000121441970"),
        ("0000000121441970", "ISNI%7C0000000121441970"),
    ],
)
async def test_a_wikidata_id_or_an_isni_is_looked_up_as_the_source_id(
    typed: str, lookup: str
) -> None:
    """The source's own id for the record finds the one cluster, with no guessing."""
    url = f"{BASE}/viaf/sourceID/{lookup}"
    provider, http = _provider(**{url: _load("tolkien.json")})

    found = await provider.search("person", typed)

    assert [c.external_id for c in found] == [TOLKIEN]
    assert http.requests[0].url == url


async def test_a_second_page_of_a_looked_up_id_is_empty() -> None:
    """An id names one record, so there is nothing after it."""
    provider, http = _provider()

    assert await provider.search("person", TOLKIEN, offset=1) == []
    assert await provider.search("person", "Q892", offset=1) == []
    assert http.requests == []


async def test_a_cluster_is_fetched_with_dates_occupations_and_shared_ids() -> None:
    """Dates keep what VIAF gives; occupations are the Library of Congress's."""
    provider, _ = _provider()

    record = await provider.fetch("person", TOLKIEN)

    assert record.external_id == TOLKIEN
    assert record.fields == {
        "name": "J.R.R. Tolkien",
        "birth_date": "1892-01-03",
        "death_date": "1973-09-02",
        "occupations": ["poets", "philologists", "novelists", "college teachers"],
        "viaf_id": TOLKIEN,
        "wikidata_id": "Q892",
        "isni": "0000000121441970",
        "url": f"{BASE}/en/viaf/{TOLKIEN}",
    }
    assert record.identifiers == (
        "isni:0000000121441970",
        f"viaf:{TOLKIEN}",
        "wikidata:Q892",
    )


async def test_a_record_page_with_no_see_also_is_only_the_record() -> None:
    """A cluster that points nowhere has nothing related."""
    provider, _ = _provider()

    page = await provider.record("person", TOLKIEN)

    assert page.record.title == "J.R.R. Tolkien"
    assert (page.summary, page.related) == (None, ())


def _see_also(tag: int, number: object, *subfields: tuple[str, str]) -> dict[str, Any]:
    parts = [{"code": code, "content": content} for code, content in subfields]
    entry: dict[str, Any] = {
        "ns1:datafield": {
            "tag": tag,
            "ns1:subfield": parts[0] if len(parts) == 1 else parts,
        }
    }
    if number is not None:
        entry["viafLink"] = number
    return entry


def _pointing(*entries: dict[str, Any]) -> dict[str, Any]:
    body = deepcopy(_load("tolkien.json"))
    cluster = next(iter(body.values()))
    cluster["ns1:x500s"] = {"ns1:x500": list(entries)}
    return body


async def test_see_also_entries_are_the_related_people_and_organisations() -> None:
    """Each record is listed once, and only where there is one to open."""
    body = _pointing(
        _see_also(510, 366161938144039870007, ("a", "21st Century Fox (Firm)")),
        _see_also(500, 16323274, ("a", "Capdevila, F."), ("d", "1950-")),
        _see_also(500, 16323274, ("a", "Capdevila, F.")),
        _see_also(510, 128148177, ("a", "Disney"), ("b", "Television")),
        _see_also(551, 5, ("a", "Burbank, Calif.")),
        _see_also(500, None, ("a", "Nobody, A.")),
        _see_also(500, 7, ("x", "No name")),
        _see_also(500, int(TOLKIEN), ("a", "Itself")),
    )
    provider, _ = _provider(**{f"{BASE}/viaf/{TOLKIEN}": body})

    page = await provider.record("person", TOLKIEN)

    assert [(g.key, g.label, g.kind, g.total) for g in page.related] == [
        ("related_organisations", "Related organisations", "organisation", None),
        ("related_people", "Related people", "person", None),
    ]
    organisations, people = page.related
    assert [r.title for r in organisations.records] == [
        "21st Century Fox (Firm)",
        "Disney Television",
    ]
    assert organisations.records[0].external_id == "366161938144039870007"
    assert [(r.title, r.details) for r in people.records] == [
        ("F. Capdevila", ("1950-",))
    ]


async def test_a_long_list_of_related_names_says_how_many_there_are() -> None:
    """A page lists the first fifty."""
    body = _pointing(
        *(_see_also(500, n, ("a", f"Person {n}")) for n in range(1000, 1060))
    )
    provider, _ = _provider(**{f"{BASE}/viaf/{TOLKIEN}": body})

    (people,) = (await provider.record("person", TOLKIEN)).related

    assert (len(people.records), people.total) == (50, 60)


async def test_a_newer_long_number_is_read() -> None:
    """VIAF's newer numbers are 21 digits, which a related record may carry."""
    long = "366161938144039870007"
    provider, http = _provider()
    _answer(http, f"{BASE}/viaf/{long}", b"Not Found", status=404)

    assert await provider.search("organisation", long) == []
    assert http.requests[-1].url == f"{BASE}/viaf/{long}"


async def test_a_number_nobody_has_is_not_found() -> None:
    """Fetching a record that is not there is the application's not-found."""
    provider, http = _provider()
    _answer(http, f"{BASE}/viaf/42", b"Not Found", status=404)

    with pytest.raises(NotFoundError):
        await provider.fetch("person", "42")
    with pytest.raises(NotFoundError):
        await provider.record("person", "42")


async def test_a_number_that_is_not_digits_is_never_asked() -> None:
    """VIAF answers a non-number with a server error, so it is refused here."""
    provider, http = _provider()

    with pytest.raises(NotFoundError):
        await provider.fetch("person", "Q892")
    assert http.requests == []


async def test_a_place_is_not_a_person() -> None:
    """A number that names a place is not found as a person."""
    body = _load("tolkien.json")
    body["ns1:VIAFCluster"]["ns1:nameType"] = "Geographic"
    provider, _ = _provider(**{f"{BASE}/viaf/{TOLKIEN}": body})

    with pytest.raises(NotFoundError):
        await provider.fetch("person", TOLKIEN)
    assert await provider.search("person", TOLKIEN) == []


async def test_find_reads_its_own_number_then_the_ids_others_know_it_by() -> None:
    """A shared VIAF number is read directly; Wikidata and ISNI are source ids."""
    wikidata = f"{BASE}/viaf/sourceID/WKP%7CQ892"
    provider, http = _provider(**{wikidata: _load("tolkien.json")})

    by_number = await provider.find("person", [f"viaf:{TOLKIEN}"])
    by_wikidata = await provider.find("person", ["imdb:nm0000001", "wikidata:Q892"])

    assert [c.external_id for c in by_number] == [TOLKIEN]
    assert [c.external_id for c in by_wikidata] == [TOLKIEN]
    assert [r.url for r in http.requests] == [f"{BASE}/viaf/{TOLKIEN}", wikidata]


async def test_find_is_not_asked_for_an_id_it_cannot_look_up() -> None:
    """VIAF cannot find by an IMDb id or a malformed one, so asks nothing."""
    provider, http = _provider()

    assert await provider.find("person", ["imdb:nm0000174", "viaf:abc", "isni:x"]) == []
    assert http.requests == []


async def test_find_tries_the_next_id_when_the_first_is_unknown() -> None:
    """A source id VIAF does not hold is a 404, so the next id is tried."""
    provider, http = _provider()
    _answer(http, f"{BASE}/viaf/sourceID/WKP%7CQ1", b"Not Found", status=404)
    _answer(
        http, f"{BASE}/viaf/sourceID/ISNI%7C0000000121441970", _load("tolkien.json")
    )

    found = await provider.find("person", ["wikidata:Q1", "isni:0000000121441970"])

    assert [c.external_id for c in found] == [TOLKIEN]


async def test_find_answers_nothing_for_a_place() -> None:
    """The id names a cluster that is not a person or an organisation."""
    body = _load("tolkien.json")
    body["ns1:VIAFCluster"]["ns1:nameType"] = "Geographic"
    provider, _ = _provider(**{f"{BASE}/viaf/{TOLKIEN}": body})

    assert await provider.find("person", [f"viaf:{TOLKIEN}"]) == []


async def test_it_offers_no_pictures() -> None:
    """Nothing here has a picture to fetch."""
    provider, _ = _provider()

    with pytest.raises(NotFoundError):
        await provider.image("x")
    with pytest.raises(NotFoundError):
        await provider.large_image("x")


async def test_it_has_only_the_person_kind() -> None:
    """Any other kind is refused, whichever call asks."""
    provider, _ = _provider()

    for call in (
        provider.search("movie", "x"),
        provider.fetch("movie", "1"),
        provider.record("movie", "1"),
        provider.find("movie", ["viaf:1"]),
    ):
        with pytest.raises(UnknownRecordKindError):
            await call


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (429, SourceFailure.RATE_LIMITED),
        (503, SourceFailure.UNREACHABLE),
        (403, SourceFailure.KEY_REJECTED),
    ],
)
async def test_a_refused_reply_is_the_source_being_unavailable(
    status: int, failure: SourceFailure
) -> None:
    """The reply's status says why, for the source's health record."""
    provider, http = _provider()
    _answer(http, SEARCH, b"no", status=status)

    with pytest.raises(ProviderUnavailableError) as raised:
        await provider.search("person", "pixar")

    assert raised.value.failure is failure


async def test_an_unreachable_source_and_an_unreadable_reply_are_said_so() -> None:
    """A network failure and a body that is not JSON are different failures."""
    provider, http = _provider()
    http.reply(SEARCH, OutboundHttpError(OutboundFailure.TIMEOUT))
    with pytest.raises(ProviderUnavailableError) as unreachable:
        await provider.search("person", "pixar")
    assert unreachable.value.failure is SourceFailure.TIMEOUT

    _answer(http, SEARCH, b"<html>the website</html>")
    with pytest.raises(ProviderUnavailableError) as unreadable:
        await provider.search("person", "pixar")
    assert unreadable.value.failure is SourceFailure.UNREADABLE


def test_the_xml_prefixes_viaf_numbers_are_never_read() -> None:
    """The same reply under other prefixes reads the same."""
    body = _load("tolkien.json")
    renumbered = json.loads(json.dumps(body).replace("ns1:", "ns7:"))

    assert viaf_records.cluster_of(renumbered) == viaf_records.cluster_of(body)
    assert viaf_records.viaf_id(viaf_records.cluster_of(body) or {}) == TOLKIEN


def test_a_list_of_one_and_a_typed_value_read_as_they_would_in_a_list() -> None:
    """XML's list of one is the bare value, and a typed value holds `content`."""
    cluster = viaf_records.plain(deepcopy(_load("tolkien.json")))["VIAFCluster"]
    heading = cluster["mainHeadings"]["data"][0]
    cluster["mainHeadings"]["data"] = heading
    cluster["viafID"] = {"xsi:type": "xsd:string", "content": TOLKIEN}

    assert viaf_records.heading(cluster) == heading["text"]
    assert viaf_records.viaf_id(cluster) == TOLKIEN
    assert viaf_records.listed(None) == []
    assert viaf_records.text(True) is None
    assert viaf_records.text("  ") is None


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("1892-01-03", "1892-01-03"),
        ("1892", "1892"),
        ("1892-01", "1892-01"),
        ("0000", None),
        ("9999", None),
        ("c. 1500", None),
        (None, None),
    ],
)
def test_a_date_is_kept_as_full_as_it_is_known(
    given: str | None, expected: str | None
) -> None:
    """An unknown year (0000, 9999) and free text are not dates."""
    assert viaf_records.date({"birthDate": given}, "birthDate") == expected


def test_a_cluster_without_a_number_is_not_one() -> None:
    """A lookup that answered `{}` (an id VIAF does not hold) has no cluster."""
    assert viaf_records.cluster_of({}) is None
    assert (
        viaf_records.cluster_of({"ns1:VIAFCluster": {"ns1:nameType": "Personal"}})
        is None
    )
    assert viaf_records.clusters({"searchRetrieveResponse": {}}) == []


@pytest.mark.parametrize(
    ("heading", "name"),
    [
        ("Scull, Christina.", "Christina Scull"),
        ("Tolkien, J.R.R. (John Ronald Reuel), 1892-1973", "J.R.R. Tolkien"),
        ("Disney, Walt D.", "Walt D. Disney"),
    ],
)
def test_a_full_stop_ends_only_an_initial(heading: str, name: str) -> None:
    """A spelt-out forename loses the stop VIAF ends it with; an initial keeps it."""
    assert viaf_provider._written(heading, personal=True)[0] == name


async def test_a_person_is_not_found_as_an_organisation() -> None:
    """A number, an id or a pasted link answers only for the kind that was asked."""
    provider, _ = _provider()

    assert await provider.search("organisation", TOLKIEN) == []
    assert await provider.find("organisation", [f"viaf:{TOLKIEN}"]) == []
    with pytest.raises(NotFoundError):
        await provider.fetch("organisation", TOLKIEN)
    with pytest.raises(NotFoundError):
        await provider.record("organisation", TOLKIEN)

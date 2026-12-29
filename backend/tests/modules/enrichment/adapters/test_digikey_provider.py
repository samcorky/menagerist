"""DigiKey as a source: how it signs in, what it asks and what it reads."""

import json
import re
from base64 import urlsafe_b64encode
from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import parse_qs

import pytest
import time_machine

from app.modules.enrichment.adapters.providers.digikey_provider import (
    BASE_URL,
    TOKEN_URL,
    DigiKeyProvider,
)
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

KEYWORD = f"{BASE_URL}/products/v4/search/keyword"
SECRET = "not-a-real-digikey-secret"
DETAILED = "Linear Voltage Regulator IC Positive Adjustable 1 Output 1.5A TO-220"
PHOTO = "Volume0/opasdata/d220001/medias/images/2660/497-1575-5-ND.jpg"


def ref(path: str) -> str:
    """A photo's path as the provider names it: one URL-safe base64 segment."""
    return urlsafe_b64encode(path.encode()).decode().rstrip("=")


PHOTO_REF = ref(PHOTO)


def packaging(number: str) -> dict[str, object]:
    """One way DigiKey sells a part, under its own number for it."""
    return {"DigiKeyProductNumber": number}


# Trimmed from DigiKey's reply for an LM317T, 29 December 2026.
PART = {
    "Description": {
        "ProductDescription": "IC REG LINEAR POS ADJ 1.5A TO220",
        "DetailedDescription": (
            "Linear Voltage Regulator IC Positive Adjustable 1 Output 1.5A TO-220"
        ),
    },
    "Manufacturer": {"Id": 497, "Name": "STMicroelectronics"},
    "ManufacturerProductNumber": "LM317T",
    "UnitPrice": 0.91,
    "ProductUrl": (
        "https://www.digikey.co.uk/en/products/detail/stmicroelectronics/LM317T/"
        + "1123"
    ),
    "DatasheetUrl": "https://www.st.com/resource/en/datasheet/lm317.pdf",
    "PhotoUrl": f"https://mm.digikey.com/{PHOTO}",
    "ProductVariations": [
        {**packaging("497-1575-5-ND"), "PackageType": {"Name": "Tube"}}
    ],
    "ProductStatus": {"Id": 0, "Status": "Active"},
    "Parameters": [
        {"ParameterText": "Output Type", "ValueText": "Adjustable"},
        {"ParameterText": "Voltage - Input (Max)", "ValueText": "40V"},
        {"ParameterText": "Voltage Dropout (Max)", "ValueText": "-"},
        {"ParameterText": "Package / Case", "ValueText": "TO-220-3"},
        {"ParameterText": "Supplier Device Package", "ValueText": "TO-220"},
        "stray",
    ],
    "Category": {
        "Name": "Integrated Circuits (ICs)",
        "ChildCategories": [
            {
                "Name": "Power Management (PMIC)",
                "ChildCategories": [{"Name": "Voltage Regulators - Linear"}],
            }
        ],
    },
    "Series": {"Id": 818, "Name": "-"},
}
OTHER_MAKER = {
    **PART,
    "Manufacturer": {"Name": "onsemi"},
    "ManufacturerProductNumber": "LM317TG",
    "ProductVariations": [packaging("LM317TGOS-ND")],
}


def served(
    url: str, body: object, status: int = 200, content_type: str | None = None
) -> OutboundResponse:
    """A reply from `url` carrying `body` (bytes, or JSON for anything else)."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {"content-type": content_type} if content_type else {}
    return OutboundResponse(url=url, status=status, body=raw, headers=headers)


class DigiKey(InMemoryOutboundHttp):
    """DigiKey giving numbered tokens, and answering searches with `replies` in turn."""

    def __init__(
        self,
        *replies: tuple[object, int] | tuple[object, int, dict[str, str]],
        lasts: int = 599,
    ) -> None:
        super().__init__()
        self._left = list(replies) or [({"Products": [PART]}, 200)]
        self._lasts = lasts
        self.tokens = 0

    async def post(
        self,
        url: str,
        *,
        content: bytes,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
    ) -> OutboundResponse:
        """Answer as DigiKey would."""
        if url == TOKEN_URL:
            self.tokens += 1
            token = {"access_token": f"token-{self.tokens}", "expires_in": self._lasts}
            self.reply(url, served(url, token))
        else:
            reply = self._left.pop(0) if len(self._left) > 1 else self._left[0]
            body, status, *extra = reply
            response = served(url, body, status)
            if extra:
                response = OutboundResponse(
                    url=url, status=status, body=response.body, headers=extra[0]
                )
            self.reply(url, response)
        return await super().post(
            url, content=content, headers=headers, max_bytes=max_bytes
        )


def digikey(http: InMemoryOutboundHttp) -> DigiKeyProvider:
    """A provider with an application set, on DigiKey's UK site."""
    return DigiKeyProvider(http, "an-id", SECRET, site="UK", language="en")


def details_url(number: str) -> str:
    """The address of a part's details."""
    return f"{BASE_URL}/products/v4/search/{number}/productdetails"


def test_it_describes_itself_as_keyed_and_keeping_nothing() -> None:
    """It needs both halves of the application, and its data is never kept."""
    provider = digikey(InMemoryOutboundHttp())
    info = provider.info

    assert (info.key, info.needs_api_key, provider.has_api_key) == (
        "digikey",
        True,
        True,
    )
    assert [kind.key for kind in info.kinds] == ["part"]
    assert (info.storage_allowed, info.pictures_saveable) == (False, False)
    assert info.attribution == "Data from DigiKey."
    for half in (("an-id", None), (None, SECRET)):
        assert DigiKeyProvider(InMemoryOutboundHttp(), *half).has_api_key is False


async def test_it_signs_in_with_the_secret_in_the_body_and_searches() -> None:
    """The token and the locale go on each search, which is a JSON POST."""
    http = DigiKey()

    [found] = await digikey(http).search("part", "  LM317T  ", limit=5)

    token, search = http.requests
    assert token.url == TOKEN_URL
    assert SECRET not in token.url
    assert parse_qs(token.content.decode()) == {
        "client_id": ["an-id"],
        "client_secret": [SECRET],
        "grant_type": ["client_credentials"],
    }
    assert (search.method, search.url) == ("POST", KEYWORD)
    assert json.loads(search.content) == {"Keywords": "LM317T", "Limit": 5, "Offset": 0}
    assert search.headers["Authorization"] == "Bearer token-1"
    assert search.headers["X-DIGIKEY-Client-Id"] == "an-id"
    assert search.headers["X-DIGIKEY-Locale-Site"] == "UK"
    assert search.headers["X-DIGIKEY-Locale-Language"] == "en"
    assert found.external_id == "497-1575-5-ND"
    assert found.title == "LM317T"
    assert found.details == (
        "STMicroelectronics",
        "IC REG LINEAR POS ADJ 1.5A TO220",
        "Voltage Regulators - Linear",
    )
    assert found.image == PHOTO_REF
    assert found.url == PART["ProductUrl"]
    assert found.link_detail == "DigiKey 497-1575-5-ND"
    assert found.identifiers == ()


async def test_exact_part_numbers_lead_their_window_which_is_digikeys_own() -> None:
    """One part to each of DigiKey's places, so paging neither skips nor repeats.

    An exact match from outside the window is not added to it.
    """
    elsewhere = {**PART, "ProductVariations": [packaging("ELSEWHERE-ND")]}
    http = DigiKey(
        (
            {"ExactMatches": [OTHER_MAKER, elsewhere], "Products": [PART, OTHER_MAKER]},
            200,
        )
    )
    provider = digikey(http)

    first = await provider.search("part", "LM317", limit=2)
    later = await provider.search("part", "LM317", limit=2, offset=2)

    assert [c.external_id for c in first] == ["LM317TGOS-ND", "497-1575-5-ND"]
    assert [c.external_id for c in later] == ["LM317TGOS-ND", "497-1575-5-ND"]
    assert json.loads(http.requests[-1].content) == {
        "Keywords": "LM317",
        "Limit": 2,
        "Offset": 2,
    }


async def test_a_part_with_no_number_and_blank_words_are_left_out() -> None:
    """Nothing is asked for blank words; a row without DigiKey's number is no result."""
    unnumbered = {**PART, "ProductVariations": [packaging("?!"), "x"]}
    http = DigiKey(
        ({"Products": [unnumbered, {**PART, "ProductVariations": None}]}, 200)
    )
    provider = digikey(http)

    assert await provider.search("part", "   ") == []
    assert http.requests == []
    assert await provider.search("part", "LM317T") == []


async def test_a_token_is_kept_until_it_is_about_to_run_out() -> None:
    """Two searches share a token; one asked near its end gets a new one."""
    http = DigiKey()
    provider = digikey(http)

    with time_machine.travel("2026-12-29 10:00:00Z", tick=False) as clock:
        await provider.search("part", "LM317T")
        await provider.search("part", "LM317T")
        assert http.tokens == 1
        clock.shift(timedelta(minutes=9, seconds=30))
        await provider.search("part", "LM317T")

    assert http.tokens == 2


async def test_a_refused_token_is_replaced_once_then_reported() -> None:
    """A 401 gets a new token and asks again; a second 401 means a bad key."""
    http = DigiKey(({}, 401), ({"Products": [PART]}, 200))
    [found] = await digikey(http).search("part", "LM317T")
    assert found.external_id == "497-1575-5-ND"
    assert http.tokens == 2

    with pytest.raises(ProviderUnavailableError) as raised:
        await digikey(
            DigiKey(
                ({}, 401),
            )
        ).search("part", "LM317T")
    assert raised.value.failure is SourceFailure.KEY_REJECTED


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_a_token_refused_outright_is_a_rejected_key(status: int) -> None:
    """DigiKey refuses a wrong client ID or secret at the token."""
    http = InMemoryOutboundHttp()
    http.reply(TOKEN_URL, served(TOKEN_URL, {"ErrorMessage": "no"}, status))

    with pytest.raises(ProviderUnavailableError) as raised:
        await digikey(http).search("part", "LM317T")

    assert raised.value.failure is SourceFailure.KEY_REJECTED


async def test_without_both_halves_nothing_is_sent() -> None:
    """A missing secret is reported as missing, without contacting DigiKey."""
    http = InMemoryOutboundHttp()

    with pytest.raises(ProviderUnavailableError) as raised:
        await DigiKeyProvider(http, "an-id", None).search("part", "LM317T")

    assert raised.value.failure is SourceFailure.KEY_MISSING
    assert http.requests == []


async def test_a_token_reply_without_a_token_is_unreadable() -> None:
    """A token reply missing its token or its lifetime cannot be used."""
    http = InMemoryOutboundHttp()
    http.reply(TOKEN_URL, served(TOKEN_URL, {"access_token": "t"}))

    with pytest.raises(ProviderUnavailableError) as raised:
        await digikey(http).search("part", "LM317T")

    assert raised.value.failure is SourceFailure.UNREADABLE


async def test_the_token_host_being_down_is_unreachable() -> None:
    """A token request that cannot connect is a source to try again later."""
    http = InMemoryOutboundHttp()
    http.reply(TOKEN_URL, OutboundHttpError(OutboundFailure.NETWORK))

    with pytest.raises(
        ProviderUnavailableError, match="could not be reached"
    ) as raised:
        await digikey(http).search("part", "LM317T")

    assert raised.value.__notes__ == ["get an access token"]


async def test_too_many_lookups_asks_to_wait() -> None:
    """A 429 asks for DigiKey's own wait, or a minute without one."""
    http = DigiKey(({}, 429))

    with pytest.raises(ProviderUnavailableError) as raised:
        await digikey(http).search("part", "LM317T")

    assert raised.value.retry_after == 60
    assert raised.value.__notes__ == ["post /products/v4/search/keyword"]


async def test_a_search_reply_that_is_not_json_is_unreadable() -> None:
    """A search that answers with something else cannot be used."""
    http = DigiKey((b"<html>", 200))

    with pytest.raises(ProviderUnavailableError) as raised:
        await digikey(http).search("part", "LM317T")

    assert raised.value.failure is SourceFailure.UNREADABLE


async def test_a_part_is_fetched_by_its_digikey_number_with_its_parameters() -> None:
    """Its own fields, then each parameter as a field, a dash meaning none."""
    http = DigiKey()
    url = details_url("497-1575-5-ND")
    http.reply(url, served(url, {"Product": PART}))

    record = await digikey(http).fetch("part", "497-1575-5-ND")

    get = http.requests[-1]
    assert (get.method, get.url) == ("GET", url)
    assert get.headers["X-DIGIKEY-Locale-Site"] == "UK"
    assert record.external_id == "497-1575-5-ND"
    assert record.image == PHOTO_REF
    assert record.identifiers == ()
    assert record.fields == {
        "manufacturer_part_number": "LM317T",
        "manufacturer": "STMicroelectronics",
        "description": (
            "Linear Voltage Regulator IC Positive Adjustable 1 Output 1.5A TO-220"
        ),
        "product_description": "IC REG LINEAR POS ADJ 1.5A TO220",
        "category": "Voltage Regulators - Linear",
        "status": "Active",
        "datasheet": "https://www.st.com/resource/en/datasheet/lm317.pdf",
        "product_url": PART["ProductUrl"],
        "output_type": "Adjustable",
        "voltage_input_max": "40V",
        "package_case": "TO-220-3",
        "supplier_device_package": "TO-220",
    }


async def test_a_part_number_is_sent_escaped() -> None:
    """A slash in DigiKey's number stays part of it."""
    http = DigiKey()
    url = details_url("296-LM317T%2FLF01-ND")
    http.reply(url, served(url, {"Product": PART}))

    await digikey(http).fetch("part", "296-LM317T/LF01-ND")

    assert http.requests[-1].url == url


async def test_a_part_is_read_as_its_page_shows_it() -> None:
    """Its record is a result under the number asked for, with the long description."""
    http = DigiKey()
    url = details_url("497-1575-5-ND")
    http.reply(url, served(url, {"Product": PART}))

    page = await digikey(http).record("part", "497-1575-5-ND")

    assert page.record.external_id == "497-1575-5-ND"
    assert page.summary == DETAILED


def associations_url(number: str) -> str:
    """The address of the parts DigiKey lists with a part."""
    return f"{BASE_URL}/products/v4/search/{number}/associations"


# Trimmed from DigiKey's answer for the BME280 on 29 December 2026.
ASSOCIATIONS = {
    "ProductAssociations": {
        "Kits": [],
        "MatingProducts": [],
        "AssociatedProducts": [],
        "ForUseWithProducts": [
            {
                "ProductUrl": "https://www.digikey.co.uk/en/products/detail/sparkfun-electronics/13676/5762409",
                "Description": "BME280 ATMOSPHERIC SENSOR NO HDR",
                "Manufacturer": {"Id": 1568, "Name": "SparkFun Electronics"},
                "ManufacturerProductNumber": "13676",
                "UnitPrice": "25.5",
                "QuantityAvailable": 122,
                "DigiKeyProductNumber": "1568-13676-ND",
            },
            {
                "ProductUrl": "https://www.digikey.co.uk/en/products/detail/adafruit-industries-llc/2652/5604372",
                "Description": "SENSOR HUM/PRESS I2C/SPI BME280",
                "Manufacturer": {"Id": 1528, "Name": "Adafruit Industries LLC"},
                "ManufacturerProductNumber": "2652",
                "DigiKeyProductNumber": "1528-2652-ND",
            },
            {"Description": "no numbers", "Manufacturer": {"Name": "Nobody"}},
        ],
    }
}


async def test_a_part_s_page_lists_the_parts_digikey_says_go_with_it() -> None:
    """Each list DigiKey gives is a group; empty ones and rows without numbers go."""
    http = DigiKey()
    url = details_url("497-1575-5-ND")
    http.reply(url, served(url, {"Product": PART}))
    linked = associations_url("497-1575-5-ND")
    http.reply(linked, served(linked, ASSOCIATIONS))

    page = await digikey(http).record("part", "497-1575-5-ND")

    [group] = page.related
    assert (group.key, group.label, group.kind, group.total) == (
        "used_with",
        "Used with",
        "part",
        None,
    )
    first, second = group.records
    assert (first.external_id, first.title, first.details) == (
        "1568-13676-ND",
        "13676",
        ("SparkFun Electronics", "BME280 ATMOSPHERIC SENSOR NO HDR"),
    )
    assert first.url is not None
    assert first.url.startswith("https://www.digikey.co.uk/")
    assert first.image is None
    assert second.external_id == "1528-2652-ND"


async def test_a_part_s_page_shows_without_its_links_when_they_cannot_be_read() -> None:
    """Busy, missing or odd: the part is still shown, with no groups."""
    for reply in (
        OutboundHttpError(OutboundFailure.NETWORK),
        {"title": "Not Found"},
        {"ProductAssociations": None},
    ):
        http = DigiKey()
        url = details_url("497-1575-5-ND")
        http.reply(url, served(url, {"Product": PART}))
        linked = associations_url("497-1575-5-ND")
        http.reply(
            linked,
            reply
            if isinstance(reply, OutboundHttpError)
            else served(linked, reply, 404 if "title" in reply else 200),
        )

        page = await digikey(http).record("part", "497-1575-5-ND")

        assert page.record.external_id == "497-1575-5-ND"
        assert page.related == ()


async def test_a_long_list_keeps_the_first_and_says_how_many() -> None:
    """A part used with hundreds of boards shows fifty and the count."""
    http = DigiKey()
    url = details_url("497-1575-5-ND")
    http.reply(url, served(url, {"Product": PART}))
    rows = [
        {"ManufacturerProductNumber": f"B{n}", "DigiKeyProductNumber": f"B{n}-ND"}
        for n in range(60)
    ]
    linked = associations_url("497-1575-5-ND")
    http.reply(
        linked,
        served(linked, {"ProductAssociations": {"Kits": rows}}),
    )

    [group] = (await digikey(http).record("part", "497-1575-5-ND")).related

    assert (group.key, len(group.records), group.total) == ("kits", 50, 60)


async def test_a_part_with_no_part_number_cannot_be_shown() -> None:
    """A product with no maker's number is no record to show."""
    http = DigiKey()
    url = details_url("497-1575-5-ND")
    bare = {**PART, "ManufacturerProductNumber": None}
    http.reply(url, served(url, {"Product": bare}))

    with pytest.raises(ProviderUnavailableError):
        await digikey(http).record("part", "497-1575-5-ND")


async def test_a_number_digikey_does_not_have_is_not_found() -> None:
    """A 404, an impossible number and a reply with no product are each said so."""
    http = DigiKey()
    missing = details_url("NOPE-ND")
    http.reply(missing, served(missing, {"title": "Not Found"}, 404))
    empty = details_url("EMPTY-ND")
    http.reply(empty, served(empty, {"Product": None}))
    provider = digikey(http)

    with pytest.raises(NotFoundError):
        await provider.fetch("part", "NOPE-ND")
    with pytest.raises(NotFoundError):
        await provider.fetch("part", "../../oauth")
    with pytest.raises(ProviderUnavailableError):
        await provider.fetch("part", "EMPTY-ND")


async def test_a_part_number_from_an_item_finds_its_exact_matches() -> None:
    """One lookup, for the first `mpn`; only DigiKey's exact matches count."""
    http = DigiKey(({"ExactMatches": [PART, OTHER_MAKER], "Products": [PART]}, 200))
    provider = digikey(http)

    found = await provider.find(
        "part", ["isbn:9780000000002", "mpn:LM317T", "mpn:LM7805"]
    )

    assert [c.external_id for c in found] == ["497-1575-5-ND", "LM317TGOS-ND"]
    searches = [r for r in http.requests if r.url == KEYWORD]
    assert [json.loads(r.content)["Keywords"] for r in searches] == ["LM317T"]
    assert await provider.find("part", ["isbn:9780000000002"]) == []


def test_one_exact_match_is_still_for_the_person_to_choose() -> None:
    """Makers share part numbers, so auto-linking never takes DigiKey's one answer."""
    assert digikey(InMemoryOutboundHttp()).info.finds_for_certain is False


@pytest.mark.parametrize(
    ("headers", "wait"),
    [
        ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "5400"}, 5400),
        ({"x-ratelimit-remaining": "0"}, 3600),
        ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "soon"}, 3600),
        ({"X-RateLimit-Remaining": "12", "X-BurstLimit-Remaining": "0"}, 60),
        ({"X-RateLimit-Remaining": "999", "X-BurstLimit-Remaining": "119"}, None),
    ],
)
async def test_a_used_up_allowance_asks_to_be_left_alone_until_it_renews(
    headers: dict[str, str], wait: int | None
) -> None:
    """The day's allowance waits for its reset; the minute's for a minute; once."""
    http = DigiKey(({"Products": [PART]}, 200, headers))
    provider = digikey(http)

    await provider.search("part", "LM317T")

    assert provider.take_wait() == wait
    assert provider.take_wait() is None


async def test_only_digikey_pages_and_web_datasheets_are_offered() -> None:
    """A page off DigiKey, or a datasheet that is no web address, is left out."""
    odd = {
        **PART,
        "ProductUrl": "javascript:alert(1)",
        "DatasheetUrl": "javascript:alert(1)",
    }
    elsewhere = {
        **PART,
        "ProductUrl": "https://digikey.evil.test/x",
        "DatasheetUrl": "//mm.digikey.com/Volume0/docus/LM317T.pdf",
    }
    http = DigiKey()
    for number, row in (("ODD-ND", odd), ("ELSEWHERE-ND", elsewhere)):
        url = details_url(number)
        http.reply(url, served(url, {"Product": row}))
    provider = digikey(http)

    odd_record = await provider.fetch("part", "ODD-ND")
    elsewhere_record = await provider.fetch("part", "ELSEWHERE-ND")

    assert "product_url" not in odd_record.fields
    assert "datasheet" not in odd_record.fields
    assert "product_url" not in elsewhere_record.fields
    assert elsewhere_record.fields["datasheet"] == (
        "https://mm.digikey.com/Volume0/docus/LM317T.pdf"
    )


async def test_a_photo_is_fetched_from_digikeys_picture_host_without_the_token() -> (
    None
):
    """Small and large are the same photo, and only DigiKey's host is asked."""
    http = InMemoryOutboundHttp()
    url = f"https://mm.digikey.com/{PHOTO}"
    http.reply(url, served(url, b"\xff\xd8jpeg", content_type="image/jpeg"))
    provider = digikey(http)

    small = await provider.image(PHOTO_REF)
    large = await provider.large_image(PHOTO_REF)

    assert (small.content_type, large.data) == ("image/jpeg", b"\xff\xd8jpeg")
    assert all("Authorization" not in r.headers for r in http.requests)


async def test_a_photo_that_is_not_one_is_refused() -> None:
    """A path off the host, a missing photo and a page that is no picture."""
    http = InMemoryOutboundHttp()
    host = "https://mm.digikey.com"
    missing = "Volume0/none.jpg"
    http.reply(f"{host}/{missing}", served(f"{host}/{missing}", b"", 404))
    page = "Volume0/page.jpg"
    http.reply(
        f"{host}/{page}",
        served(f"{host}/{page}", b"<html>", content_type="text/html"),
    )
    down = "Volume0/down.jpg"
    http.reply(
        f"https://mm.digikey.com/{down}", OutboundHttpError(OutboundFailure.NETWORK)
    )
    provider = digikey(http)

    unreadable = ("not/one", "!!", "_" * 5, ref("x") + "\u00e9")
    for bad in (*map(ref, ("Volume0/../etc", "elsewhere/x.jpg", missing)), *unreadable):
        with pytest.raises(NotFoundError):
            await provider.image(bad)
    with pytest.raises(NotFoundError):
        await provider.image(urlsafe_b64encode(b"\xff\xfe").decode())
    for broken in (page, down):
        with pytest.raises(ProviderUnavailableError):
            await provider.image(ref(broken))


async def test_a_photo_named_with_marks_is_kept_on_digikeys_host() -> None:
    """DigiKey escapes some marks and leaves others, such as brackets."""
    path = "Volume0/opasdata/d220001/medias/images/1/MFG_LM317T_web(640x640).jpg"
    row = {**PART, "PhotoUrl": f"https://mm.digikey.com/{path}"}
    http = DigiKey(({"Products": [row]}, 200))

    [found] = await digikey(http).search("part", "LM317T")

    assert found.image == ref(path)


async def test_a_photo_is_named_by_one_segment_of_an_address() -> None:
    """The picture route takes no slashes, and keeps DigiKey's escapes as they are."""
    path = "Volume0/opasdata/d220001/medias/images/2660/497%7ETO220-3TO220AB%7E%7E3.JPG"
    url = f"https://mm.digikey.com/{path}"
    row = {**PART, "PhotoUrl": url}
    http = DigiKey(({"Products": [row]}, 200))
    http.reply(url, served(url, b"\xff\xd8jpeg", content_type="image/jpeg"))
    provider = digikey(http)

    [found] = await provider.search("part", "LM317T")
    assert found.image is not None
    picture = await provider.image(found.image)

    assert re.fullmatch(r"[A-Za-z0-9_-]+", found.image)
    assert picture.data == b"\xff\xd8jpeg"


async def test_a_photo_elsewhere_is_no_picture() -> None:
    """A photo on any other host is not offered."""
    http = DigiKey(
        ({"Products": [{**PART, "PhotoUrl": "https://evil.test/a.jpg"}]}, 200)
    )

    [found] = await digikey(http).search("part", "LM317T")

    assert found.image is None


async def test_only_parts_are_searched() -> None:
    """Any other kind is refused before anything is asked."""
    http = InMemoryOutboundHttp()

    with pytest.raises(UnknownRecordKindError):
        await digikey(http).search("film", "LM317T")
    assert http.requests == []

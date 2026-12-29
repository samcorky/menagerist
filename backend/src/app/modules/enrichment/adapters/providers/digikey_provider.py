"""DigiKey as an enrichment source: electronic parts by part number.

DigiKey is asked with the owner's own DigiKey application: the server gets an access
token with its client ID and secret (a token lasts ten minutes), keeps it in memory
until it is about to run out, and gets another when it is refused. A part is known by
DigiKey's own part number, as a manufacturer's part number can belong to more than
one maker; a search for one puts its exact matches first. For the same reason a
part's number is never a shared id that makes two records the same thing: an item's
part number only finds DigiKey's exact matches (`find`), for the person to choose
(`finds_for_certain`). Each reply says how much of the minute's and the day's
allowance is left, and once either is used up the source is left alone until it
renews (`take_wait`).

DigiKey's terms cover a public website or a tool for buying from DigiKey and forbid
building your own database from its data, so nothing it gives is kept on a match
(`storage_allowed`) and its pictures are shown, never saved.
"""

import binascii
import json
import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Final
from urllib.parse import quote, urlencode

import structlog

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.adapters.providers._field_names import FIELD_NAMES
from app.modules.enrichment.adapters.providers._values import (
    MAX_PICTURE_BYTES,
    picture_type,
    string_or_none,
    whole_number,
)
from app.modules.enrichment.domain.errors import (
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.provider import (
    Candidate,
    EnrichedRecord,
    ProviderImage,
    ProviderInfo,
    RecordKind,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError, noted
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import (
    OutboundReplyError,
    ReplyProblem,
    checked_get,
    checked_post,
    json_object,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from app.shared_kernel.outbound_http import OutboundHttp, OutboundResponse

logger = structlog.get_logger()

BASE_URL: Final = "https://api.digikey.com"
TOKEN_URL: Final = f"{BASE_URL}/v1/oauth2/token"
SITE_URL: Final = "https://www.digikey.com"
_HOST: Final = "api.digikey.com"
_PICTURE_HOST: Final = "mm.digikey.com"
# A photo's path on the picture host, as DigiKey writes it (`497%7ETO220-3%7E3.JPG`).
_PICTURE_PATH: Final = r"Volume\d+/[A-Za-z0-9._/%()+~-]{1,300}"
_PICTURE_URL: Final = re.compile(rf"https://mm\.digikey\.com/({_PICTURE_PATH})")
_PICTURE_REF: Final = re.compile(_PICTURE_PATH)
# The path travels as one URL-safe base64 segment, since the picture route takes no
# slashes and the `%7E` escapes in DigiKey's paths would be undone on the way.
_ENCODED_REF: Final = re.compile(r"[A-Za-z0-9_-]{1,420}")
# A product page is on one of DigiKey's country sites.
_PRODUCT_PAGE: Final = re.compile(r"https://(?:www\.)?digikey\.[a-z.]{2,8}/\S{1,500}")
# DigiKey part numbers are letters, digits and a few marks (`497-1575-5-ND`).
_PART_NUMBER: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ./#+,()-]{0,79}")
MAX_BODY_BYTES: Final = 2_097_152
MAX_TEXT: Final = 250
_MAX_LIMIT: Final = 50
# A token is replaced this long before it runs out.
_TOKEN_MARGIN: Final = timedelta(minutes=1)
_RATE_WINDOW: Final = 60
# What DigiKey says is left of its per-minute and daily allowances.
_BURST_LEFT: Final = "x-burstlimit-remaining"
_DAY_LEFT: Final = "x-ratelimit-remaining"
_DAY_RESETS: Final = "x-ratelimit-reset"
# Without a reset time, the daily allowance is waited out an hour at a time.
_DAY_WAIT: Final = 3600
# DigiKey writes a value it does not have as a dash.
_NO_VALUE: Final = frozenset({"", "-", "*"})
_UNREACHABLE: Final = "DigiKey could not be reached just now. Try again later."
_UNREADABLE: Final = "DigiKey sent a reply Menagerist could not read."
_NO_KEY: Final = (
    "DigiKey has no client ID and secret on this server. An administrator needs to "
    + "set them."
)
_BAD_KEY: Final = "DigiKey did not accept the client ID and secret set on this server."
_TRY_AGAIN: Final = frozenset(
    {ReplyProblem.FAILED, ReplyProblem.RATE_LIMITED, ReplyProblem.SERVER_ERROR}
)
_REFUSED_KEY: Final = frozenset(
    {HTTPStatus.BAD_REQUEST, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}
)
_INFO: Final = ProviderInfo(
    key="digikey",
    label="DigiKey",
    kinds=(RecordKind(key="part", label="Parts"),),
    needs_api_key=True,
    storage_allowed=False,
    attribution="Data from DigiKey.",
    website=SITE_URL,
    search_hint="Search by part number, or by words describing the part.",
    field_names=FIELD_NAMES,
    # Makers share part numbers, so one exact match is still for the person to choose.
    finds_for_certain=False,
)


class DigiKeyProvider:
    """Searches DigiKey and reads one of its parts over the outbound client."""

    def __init__(
        self,
        http: OutboundHttp,
        client_id: str | None,
        client_secret: str | None,
        *,
        site: str = "US",
        language: str = "en",
    ) -> None:
        """Initialise with the outbound client, the application and the locale."""
        self._http = http.for_service(OutboundService.DIGIKEY)
        self._client_id = client_id
        self._client_secret = client_secret
        self._site = site
        self._language = language
        self._token: str | None = None
        self._token_ends = datetime.min.replace(tzinfo=UTC)
        self._wait: int | None = None

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return _INFO

    @property
    def has_api_key(self) -> bool:
        """Whether a client ID and secret are both set."""
        return bool(self._client_id and self._client_secret)

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` parts matching `text`, exact part numbers first.

        Each window is DigiKey's own, one part to each of its places, so a later
        window neither skips nor repeats one; its exact matches lead it.
        """
        _require_kind(kind)
        words = " ".join(text[:MAX_TEXT].split())
        if not words:
            return []
        body = await self._keyword(
            words, limit=min(max(limit, 1), _MAX_LIMIT), offset=max(offset, 0)
        )
        exact = {_part_number(row) for row in _rows(body, "ExactMatches")}
        rows = sorted(_rows(body), key=lambda row: _part_number(row) not in exact)
        return _unique(_candidate(row) for row in rows)

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the parts whose manufacturer's part number is the item's.

        One lookup, for the first part number, so a lookup the throttle lets through
        is one request.
        """
        _require_kind(kind)
        numbers = [i.removeprefix("mpn:") for i in identifiers if i.startswith("mpn:")]
        if not numbers:
            return []
        body = await self._keyword(numbers[0], limit=_MAX_LIMIT, offset=0)
        return _unique(_candidate(row) for row in _rows(body, "ExactMatches"))

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the part with DigiKey part number `external_id`.

        Raises:
            NotFoundError: If the number is not one, or there is no such part.
            ProviderUnavailableError: If DigiKey cannot be reached or read.
        """
        row = await self._part(kind, external_id)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=_fields(row),
            image=_picture_ref(row.get("PhotoUrl")),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the part as its page shows it, with its longer description.

        Raises:
            NotFoundError: If the number is not one, or there is no such part.
            ProviderUnavailableError: If DigiKey cannot be reached or read.
        """
        row = await self._part(kind, external_id)
        found = _candidate(row, external_id)
        if found is None:
            raise _unreadable("part has no number")
        return SourceRecord(
            record=found,
            summary=_description(row, "Detailed"),
            related=await self._related(external_id),
        )

    async def _related(self, number: str) -> tuple[RelatedRecords, ...]:
        """The parts DigiKey lists with this one; none when it cannot say just now.

        The part's page is still worth showing without them, so a failure here is
        logged and the groups left out.
        """
        path = f"/products/v4/search/{quote(number, safe='')}/associations"
        try:
            response = await self._ask("GET", path, missing_ok=True)
            if response.status == HTTPStatus.NOT_FOUND:
                return ()
            associations = _object(response).get("ProductAssociations")
        except ProviderUnavailableError as error:
            logger.info("digikey associations unread", failure=error.failure)
            return ()
        if not isinstance(associations, dict):
            return ()
        groups = (
            _group(key, label, associations.get(source))
            for key, label, source in _ASSOCIATIONS
        )
        return tuple(group for group in groups if group is not None)

    async def image(self, ref: str) -> ProviderImage:
        """Return the photo `ref` names, never sending the token.

        Raises:
            NotFoundError: If `ref` is not a photo's path, or there is none.
            ProviderUnavailableError: If it cannot be fetched, or is not a picture.
        """
        path = _picture_path(ref)
        if path is None:
            raise NotFoundError("DigiKey has no such picture.")
        try:
            response = await checked_get(
                self._http,
                f"https://{_PICTURE_HOST}/{path}",
                host=_PICTURE_HOST,
                max_bytes=MAX_PICTURE_BYTES,
                also_return=(HTTPStatus.NOT_FOUND,),
            )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"picture {path}") from exc
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError("DigiKey has no such picture.")
        content_type = picture_type(response)
        if content_type is None:
            raise _unreadable("picture is not a picture")
        return ProviderImage(content_type=content_type, data=response.body)

    async def large_image(self, ref: str) -> ProviderImage:
        """The photo as DigiKey sends it; its pictures are never kept."""
        return await self.image(ref)

    def take_wait(self) -> int | None:
        """How long to send nothing once DigiKey says an allowance is used up."""
        wait, self._wait = self._wait, None
        return wait

    async def _part(self, kind: str, external_id: str) -> dict[str, object]:
        _require_kind(kind)
        msg = f"DigiKey has no part '{external_id}'."
        if not _PART_NUMBER.fullmatch(external_id):
            raise NotFoundError(msg)
        path = f"/products/v4/search/{quote(external_id, safe='')}/productdetails"
        response = await self._ask("GET", path, missing_ok=True)
        if response.status == HTTPStatus.NOT_FOUND:
            raise NotFoundError(msg)
        product = _object(response).get("Product")
        if not isinstance(product, dict):
            raise _unreadable("no product in the reply")
        return product

    async def _keyword(
        self, words: str, *, limit: int, offset: int
    ) -> dict[str, object]:
        body = {"Keywords": words, "Limit": limit, "Offset": offset}
        return _object(await self._ask("POST", "/products/v4/search/keyword", body))

    async def _ask(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        *,
        missing_ok: bool = False,
    ) -> OutboundResponse:
        """Ask DigiKey, getting a new token once if the one held is refused."""
        response = await self._send(method, path, body, missing_ok=missing_ok)
        if response.status == HTTPStatus.UNAUTHORIZED:
            self._token = None
            response = await self._send(method, path, body, missing_ok=missing_ok)
            if response.status == HTTPStatus.UNAUTHORIZED:
                raise ProviderUnavailableError(
                    _BAD_KEY, failure=SourceFailure.KEY_REJECTED
                )
        return response

    async def _send(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None,
        *,
        missing_ok: bool,
    ) -> OutboundResponse:
        token = await self._access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "X-DIGIKEY-Client-Id": str(self._client_id),
            "X-DIGIKEY-Locale-Site": self._site,
            "X-DIGIKEY-Locale-Language": self._language,
            "Accept": "application/json",
        }
        also = (
            HTTPStatus.UNAUTHORIZED,
            *((HTTPStatus.NOT_FOUND,) if missing_ok else ()),
        )
        try:
            if method == "GET":
                response = await checked_get(
                    self._http,
                    f"{BASE_URL}{path}",
                    host=_HOST,
                    headers=headers,
                    max_bytes=MAX_BODY_BYTES,
                    also_return=also,
                )
            else:
                response = await checked_post(
                    self._http,
                    f"{BASE_URL}{path}",
                    host=_HOST,
                    content=_json(body),
                    headers={**headers, "Content-Type": "application/json"},
                    max_bytes=MAX_BODY_BYTES,
                    also_return=also,
                )
        except OutboundReplyError as exc:
            raise noted(_unavailable(exc), f"{method.lower()} {path}") from exc
        return self._note_allowance(response)

    def _note_allowance(self, response: OutboundResponse) -> OutboundResponse:
        """Remember to wait once a reply says the minute's or the day's is used up."""
        headers = {key.lower(): value for key, value in response.headers.items()}
        if headers.get(_DAY_LEFT) == "0":
            self._wait = _number(headers.get(_DAY_RESETS)) or _DAY_WAIT
        elif headers.get(_BURST_LEFT) == "0":
            self._wait = _RATE_WINDOW
        return response

    async def _access_token(self) -> str:
        """The token held, or a new one once it is missing or about to run out."""
        if not self._client_id or not self._client_secret:
            raise ProviderUnavailableError(_NO_KEY, failure=SourceFailure.KEY_MISSING)
        now = datetime.now(UTC)
        if self._token and now < self._token_ends:
            return self._token
        # In the body, never the address, so the secret is in no log of addresses.
        form = urlencode(
            {
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "client_credentials",
            }
        )
        try:
            response = await checked_post(
                self._http,
                TOKEN_URL,
                host=_HOST,
                content=form.encode(),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                max_bytes=MAX_BODY_BYTES,
            )
            body = json_object(response)
        except OutboundReplyError as exc:
            if exc.status in _REFUSED_KEY:
                logger.warning("digikey token refused", status=exc.status)
                raise ProviderUnavailableError(
                    _BAD_KEY, failure=SourceFailure.KEY_REJECTED
                ) from exc
            raise noted(_unavailable(exc), "get an access token") from exc
        token = string_or_none(body.get("access_token"))
        lasts = whole_number(body.get("expires_in"))
        if token is None or lasts is None:
            raise _unreadable("no token in the reply")
        self._token = token
        self._token_ends = now + timedelta(seconds=lasts) - _TOKEN_MARGIN
        return token


def _json(body: dict[str, object] | None) -> bytes:
    return json.dumps(body or {}).encode()


def _object(response: OutboundResponse) -> dict[str, object]:
    try:
        return json_object(response)
    except OutboundReplyError as exc:
        raise _unreadable("not a json object") from exc


def _rows(body: dict[str, object], key: str = "Products") -> list[dict[str, object]]:
    rows = body.get(key)
    return (
        [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    )


def _unique(
    found: Iterator[Candidate | None] | list[Candidate | None],
) -> list[Candidate]:
    seen: set[str] = set()
    unique: list[Candidate] = []
    for candidate in found:
        if candidate is not None and candidate.external_id not in seen:
            seen.add(candidate.external_id)
            unique.append(candidate)
    return unique


def _part_number(row: dict[str, object]) -> str | None:
    """DigiKey's own number for the part: its first packaging's."""
    variations = row.get("ProductVariations")
    if not isinstance(variations, list):
        return None
    for variation in variations:
        if isinstance(variation, dict):
            number = _text(variation.get("DigiKeyProductNumber"))
            if number and _PART_NUMBER.fullmatch(number):
                return number
    return None


def _candidate(row: dict[str, object], number: str | None = None) -> Candidate | None:
    """A part as a result shows it; None without DigiKey's number for it."""
    number = number or _part_number(row)
    mpn = _text(row.get("ManufacturerProductNumber"))
    if number is None or mpn is None:
        return None
    details = (
        _manufacturer(row),
        _description(row, "Product"),
        _category(row),
    )
    return Candidate(
        external_id=number,
        title=mpn,
        details=tuple(detail for detail in details if detail),
        image=_picture_ref(row.get("PhotoUrl")),
        url=_product_page(row),
        link_detail=f"DigiKey {number}",
    )


# DigiKey's lists of parts linked to a part, in the words shown for each. Its
# recommendations are left out: they are suggestions, not links it states.
_ASSOCIATIONS: Final = (
    ("used_with", "Used with", "ForUseWithProducts"),
    ("kits", "In kits", "Kits"),
    ("mates_with", "Mates with", "MatingProducts"),
    ("goes_with", "Goes with", "AssociatedProducts"),
)
_MAX_RELATED: Final = 50


def _group(key: str, label: str, rows: object) -> RelatedRecords | None:
    """One of DigiKey's lists as a group of related parts; None when it is empty."""
    if not isinstance(rows, list):
        return None
    found = _unique(_associated(row) for row in rows if isinstance(row, dict))
    if not found:
        return None
    return RelatedRecords(
        key=key,
        label=label,
        kind="part",
        records=tuple(found[:_MAX_RELATED]),
        total=len(found) if len(found) > _MAX_RELATED else None,
    )


def _associated(row: dict[str, object]) -> Candidate | None:
    """A linked part as DigiKey lists it: shorter than a search result, no photo."""
    number = _text(row.get("DigiKeyProductNumber"))
    mpn = _text(row.get("ManufacturerProductNumber"))
    if number is None or mpn is None or not _PART_NUMBER.fullmatch(number):
        return None
    details = (_manufacturer(row), _text(row.get("Description")))
    return Candidate(
        external_id=number,
        title=mpn,
        details=tuple(detail for detail in details if detail),
        url=_product_page(row),
    )


def _fields(row: dict[str, object]) -> dict[str, object]:
    """The part's fields by DigiKey's names, then each of its parameters."""
    fields: dict[str, object] = {
        "manufacturer_part_number": _text(row.get("ManufacturerProductNumber")),
        "manufacturer": _manufacturer(row),
        "description": _description(row, "Detailed"),
        "product_description": _description(row, "Product"),
        "category": _category(row),
        "series": _named(row.get("Series")),
        "status": _status(row),
        "datasheet": _datasheet(row),
        "product_url": _product_page(row),
    }
    for name, value in _parameters(row):
        fields.setdefault(name, value)
    return {key: value for key, value in fields.items() if value is not None}


def _parameters(row: dict[str, object]) -> Iterator[tuple[str, str]]:
    """Each parameter as a field name and its value as DigiKey writes it."""
    parameters = row.get("Parameters")
    if not isinstance(parameters, list):
        return
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        name = _field_name(_text(parameter.get("ParameterText")))
        value = _text(parameter.get("ValueText"))
        if name and value:
            yield name, value


def _field_name(text: str | None) -> str | None:
    """`Voltage - Rated` as `voltage_rated`, `Package / Case` as `package_case`."""
    if text is None:
        return None
    name = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return name or None


def _manufacturer(row: dict[str, object]) -> str | None:
    return _named(row.get("Manufacturer"))


def _category(row: dict[str, object]) -> str | None:
    """The narrowest category DigiKey files the part under."""
    category = row.get("Category")
    name: str | None = None
    while isinstance(category, dict):
        name = _text(category.get("Name")) or name
        children = category.get("ChildCategories")
        category = children[0] if isinstance(children, list) and children else None
    return name


def _status(row: dict[str, object]) -> str | None:
    status = row.get("ProductStatus")
    return _text(status.get("Status")) if isinstance(status, dict) else None


def _description(row: dict[str, object], which: str) -> str | None:
    description = row.get("Description")
    if not isinstance(description, dict):
        return None
    return _text(description.get(f"{which}Description"))


def _named(value: object) -> str | None:
    return _text(value.get("Name")) if isinstance(value, dict) else None


def _product_page(row: dict[str, object]) -> str | None:
    """The part's page on a DigiKey site; any other address is not offered."""
    text = _text(row.get("ProductUrl"))
    return text if text and _PRODUCT_PAGE.fullmatch(text) else None


def _datasheet(row: dict[str, object]) -> str | None:
    """The datasheet's web address, a maker's or DigiKey's; nothing but http(s)."""
    text = _text(row.get("DatasheetUrl"))
    if text and text.startswith("//"):
        text = f"https:{text}"
    if text is None or " " in text or not text.startswith(("https://", "http://")):
        return None
    return text


def _number(text: str | None) -> int | None:
    """A whole number written as text, as headers carry them."""
    return int(text) if text and text.isdigit() else None


def _picture_ref(url: object) -> str | None:
    """The path of a photo on DigiKey's picture host, or None for any other."""
    text = _text(url)
    found = _PICTURE_URL.fullmatch(text) if text else None
    if found is None:
        return None
    return urlsafe_b64encode(found.group(1).encode()).decode().rstrip("=")


def _picture_path(ref: str) -> str | None:
    """The photo's path a reference stands for, or None when it is not one."""
    if not _ENCODED_REF.fullmatch(ref):
        return None
    try:
        path = urlsafe_b64decode(ref + "=" * (-len(ref) % 4)).decode()
    except binascii.Error, UnicodeDecodeError:
        return None
    usable = _PICTURE_REF.fullmatch(path) and ".." not in path
    return path if usable else None


def _text(value: object) -> str | None:
    text = string_or_none(value)
    if text is None:
        return None
    text = " ".join(text.split())
    return None if text in _NO_VALUE else text


def _unavailable(exc: OutboundReplyError) -> ProviderUnavailableError:
    """The error for a request that failed; only the kind of failure is logged."""
    failure = exc.failure.value if exc.failure else None
    logger.warning(
        "digikey request failed",
        problem=exc.problem.value,
        failure=failure,
        status=exc.status,
    )
    wait = _RATE_WINDOW if exc.problem is ReplyProblem.RATE_LIMITED else None
    return ProviderUnavailableError(
        _UNREACHABLE if exc.problem in _TRY_AGAIN else _UNREADABLE,
        failure=failure_of(exc),
        retry_after=exc.retry_after or wait,
    )


def _unreadable(reason: str) -> ProviderUnavailableError:
    """The error for a reply that cannot be used, logged with why (never the query)."""
    logger.warning("digikey reply unreadable", reason=reason)
    return ProviderUnavailableError(_UNREADABLE, failure=SourceFailure.UNREADABLE)


def _require_kind(kind: str) -> None:
    if _INFO.kind(kind) is None:
        msg = f"DigiKey does not search '{kind}'."
        raise UnknownRecordKindError(msg)

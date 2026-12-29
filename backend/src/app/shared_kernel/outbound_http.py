"""The one way Menagerist calls out to other web services.

Every module that needs the network depends on `OutboundHttp` rather than building
its own client, so the User-Agent, timeouts, size cap and address rules are decided
in one place (the adapter in `platform/outbound_http.py`) and cannot be forgotten by
a new caller. A caller maps `OutboundHttpError` onto its own domain failures.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from app.shared_kernel.errors import InfrastructureError


class OutboundFailure(StrEnum):
    """Why a request could not be completed."""

    INVALID_URL = "invalid_url"
    BLOCKED_ADDRESS = "blocked_address"
    TOO_MANY_REDIRECTS = "too_many_redirects"
    TOO_LARGE = "too_large"
    TIMEOUT = "timeout"
    NETWORK = "network"


class OutboundService(StrEnum):
    """Who an outbound request is for, as counted in the metrics.

    A fixed name, never an address, host or query, so the number of series stays
    small and nothing a person typed reaches a label.
    """

    TMDB = "tmdb"
    DISCOGS = "discogs"
    IGDB = "igdb"
    DIGIKEY = "digikey"
    MUSICBRAINZ = "musicbrainz"
    OPEN_LIBRARY = "open_library"
    TVMAZE = "tvmaze"
    VIAF = "viaf"
    WIKIDATA = "wikidata"
    GITHUB_RELEASES = "github_releases"
    GHCR = "ghcr"
    NOMINATIM = "nominatim"
    PHOTON = "photon"
    CATAAS = "cataas"
    # Addresses people give: a link field's file, and the files an import names.
    LINKED_FILE = "linked_file"
    IMPORT_FILE = "import_file"


class OutboundHttpError(InfrastructureError):
    """A request was refused or failed before a usable response arrived."""

    def __init__(self, failure: OutboundFailure) -> None:
        super().__init__(failure.value)
        self.failure = failure


@dataclass(frozen=True, kw_only=True)
class OutboundResponse:
    """A completed response, whatever its status. Header names are lower-case."""

    url: str
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""


class OutboundHttp(Protocol):
    """Talks to the public internet and nowhere else.

    Each adapter labels the client it is given with `for_service` before using it,
    so the metrics say which service every request went to.
    """

    def for_service(self, service: OutboundService) -> OutboundHttp:
        """This client, with its requests counted under `service`."""
        ...

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        max_bytes: int | None = None,
        admin_configured: bool = False,
    ) -> OutboundResponse:
        """Fetch `url`, following redirects that stay on the public internet.

        `max_bytes` can only lower the instance's response cap. Set `admin_configured`
        only for an address an administrator chose, such as a provider's base URL, so
        that a host they trust may resolve to a private address; a URL a person typed
        or imported must never set it. `response.url` is
        the address finally read, so a caller that trusts one host can check it.

        Raises:
            OutboundHttpError: If the address is refused, the reply is too large or
                too slow, or the connection fails.
        """
        ...

    async def post(
        self,
        url: str,
        *,
        content: bytes,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
    ) -> OutboundResponse:
        """Send `content` to `url`, for a source that is only asked by `POST`.

        The address is checked as `get` checks it. A redirect is not followed, so
        neither the body nor a credential reaches another address: its reply comes
        back as it is. It is never for a change at the far end, since a request that
        could not connect may be sent again to another of the host's addresses.

        Raises:
            OutboundHttpError: If the address is refused, the reply is too large or
                too slow, or the connection fails.
        """
        ...


@dataclass(frozen=True, kw_only=True)
class RecordedRequest:
    """One request an in-memory client was asked to make."""

    url: str
    headers: Mapping[str, str]
    params: Mapping[str, str | int]
    max_bytes: int | None
    admin_configured: bool = False
    method: str = "GET"
    content: bytes = b""


class InMemoryOutboundHttp:
    """Serves canned responses by URL and records what was asked, touching no network.

    A URL with nothing registered fails as unreachable. Register an
    `OutboundHttpError` to make a URL fail the way the real client would.
    """

    def __init__(self) -> None:
        self._replies: dict[str, OutboundResponse | OutboundHttpError] = {}
        self.requests: list[RecordedRequest] = []
        # The service an adapter labelled this client with, if it has.
        self.service: OutboundService | None = None

    def for_service(self, service: OutboundService) -> InMemoryOutboundHttp:
        """This same client, noting the service; replies and requests are shared."""
        self.service = service
        return self

    def reply(self, url: str, reply: OutboundResponse | OutboundHttpError) -> None:
        """Answer requests for `url` with `reply`."""
        self._replies[url] = reply

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        max_bytes: int | None = None,
        admin_configured: bool = False,
    ) -> OutboundResponse:
        """Return what was registered for `url`, enforcing `max_bytes` on its body."""
        self.requests.append(
            RecordedRequest(
                url=url,
                headers=dict(headers or {}),
                params=dict(params or {}),
                max_bytes=max_bytes,
                admin_configured=admin_configured,
            )
        )
        return self._answer(url, max_bytes)

    async def post(
        self,
        url: str,
        *,
        content: bytes,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
    ) -> OutboundResponse:
        """Return what was registered for `url`, recording what was sent."""
        self.requests.append(
            RecordedRequest(
                url=url,
                headers=dict(headers or {}),
                params={},
                max_bytes=max_bytes,
                method="POST",
                content=content,
            )
        )
        return self._answer(url, max_bytes)

    def _answer(self, url: str, max_bytes: int | None) -> OutboundResponse:
        reply = self._replies.get(url)
        if reply is None:
            raise OutboundHttpError(OutboundFailure.NETWORK)
        if isinstance(reply, OutboundHttpError):
            raise reply
        if max_bytes is not None and len(reply.body) > max_bytes:
            raise OutboundHttpError(OutboundFailure.TOO_LARGE)
        return reply

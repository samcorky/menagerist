from typing import TYPE_CHECKING

import httpx2
import pytest
from pydantic import ValidationError

from app.platform.config.outbound_http import OutboundHttpSettings
from app.platform.outbound_http import (
    HttpxOutboundHttp,
    _alternating_families,
    bypasses_proxy,
)
from app.shared_kernel.outbound_http import (
    OutboundFailure,
    OutboundHttpError,
    OutboundService,
)

if TYPE_CHECKING:
    from collections.abc import Callable

PUBLIC = "93.184.216.34"
PROXY = "http://user:secret@proxy.internal:3128"


class Recorder:
    """Stands in for the proxy transport and notes which proxies were used."""

    def __init__(self) -> None:
        self.proxies: list[str] = []
        self.requests: list[httpx2.Request] = []

    def transport(self, proxy: str) -> httpx2.AsyncBaseTransport:
        """Build a transport for `proxy`, recording the request it later serves."""
        self.proxies.append(proxy)

        def handler(request: httpx2.Request) -> httpx2.Response:
            """Handler."""
            self.requests.append(request)
            return httpx2.Response(200, content=b"via proxy")

        return httpx2.MockTransport(handler)


def client(
    monkeypatch: pytest.MonkeyPatch,
    recorder: Recorder,
    *,
    env: dict[str, str],
    resolves: dict[str, list[str] | None] | None = None,
) -> tuple[HttpxOutboundHttp, list[httpx2.Request]]:
    """A client reading `env` as its settings, with a direct mock transport."""
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    table = resolves or {}
    direct: list[httpx2.Request] = []

    async def resolver(host: str, port: int) -> list[str]:
        """Resolver."""
        found = table.get(host, [PUBLIC])
        if found is None:
            raise OutboundHttpError(OutboundFailure.NETWORK)
        return found

    def handler(request: httpx2.Request) -> httpx2.Response:
        """Handler."""
        direct.append(request)
        return httpx2.Response(200, content=b"direct")

    outbound = HttpxOutboundHttp(
        OutboundHttpSettings(),
        version="1.2.3",
        service=OutboundService.TMDB,
        resolver=resolver,
        transport=httpx2.MockTransport(handler),
        proxy_transport=recorder.transport,
    )
    return outbound, direct


async def test_an_https_request_goes_through_the_https_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An https request goes through the https proxy."""
    recorder = Recorder()
    outbound, direct = client(monkeypatch, recorder, env={"HTTPS_PROXY": PROXY})

    response = await outbound.get("https://example.com/a", params={"p": 1})

    assert response.body == b"via proxy"
    assert recorder.proxies == [PROXY]
    assert not direct
    (request,) = recorder.requests
    assert request.url.host == PUBLIC
    assert request.headers["host"] == "example.com"
    assert str(request.url) == f"https://{PUBLIC}/a?p=1"
    assert request.headers["user-agent"].startswith("Menagerist/1.2.3 (")


async def test_an_http_request_uses_the_http_proxy_and_lower_case_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An http request uses the http proxy, and lower-case names work."""
    recorder = Recorder()
    outbound, _ = client(monkeypatch, recorder, env={"http_proxy": PROXY})

    await outbound.get("http://example.com/")

    assert recorder.proxies == [PROXY]


async def test_a_scheme_with_no_proxy_of_its_own_goes_direct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scheme with no proxy of its own goes direct, pinned to its address."""
    recorder = Recorder()
    outbound, direct = client(monkeypatch, recorder, env={"HTTP_PROXY": PROXY})

    response = await outbound.get("https://example.com/")

    assert response.body == b"direct"
    assert not recorder.proxies
    assert direct[0].url.host == PUBLIC


async def test_a_host_in_no_proxy_goes_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    """A host in NO_PROXY goes direct, pinned to its address."""
    recorder = Recorder()
    outbound, direct = client(
        monkeypatch,
        recorder,
        env={"HTTPS_PROXY": PROXY, "NO_PROXY": "other.example, .example.com"},
    )

    response = await outbound.get("https://api.example.com/")

    assert response.body == b"direct"
    assert not recorder.proxies
    assert direct[0].url.host == PUBLIC


@pytest.mark.parametrize(
    "url", ["https://internal.example/", "https://10.0.0.5/", "https://[::1]/"]
)
async def test_a_target_that_is_private_here_is_refused_before_the_proxy(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    """A target that is private here is refused before the proxy is used."""
    recorder = Recorder()
    outbound, _ = client(
        monkeypatch,
        recorder,
        env={"HTTPS_PROXY": PROXY},
        resolves={"internal.example": [PUBLIC, "10.0.0.8"]},
    )

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get(url)

    assert caught.value.failure is OutboundFailure.BLOCKED_ADDRESS
    assert not recorder.proxies


async def test_a_name_this_host_cannot_resolve_is_refused_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name this host cannot resolve is refused, as it cannot be pinned."""
    recorder = Recorder()
    outbound, _ = client(
        monkeypatch,
        recorder,
        env={"HTTPS_PROXY": PROXY},
        resolves={"proxy-only.example": None},
    )

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get("https://proxy-only.example/")

    assert caught.value.failure is OutboundFailure.NETWORK
    assert not recorder.requests


async def test_a_name_this_host_cannot_resolve_can_be_left_to_the_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With pinning off and the opt-in set, the proxy resolves such a name."""
    recorder = Recorder()
    outbound, _ = client(
        monkeypatch,
        recorder,
        env={
            "HTTPS_PROXY": PROXY,
            "MENAGERIST_HTTP_PROXY_PIN_ADDRESSES": "false",
            "MENAGERIST_HTTP_PROXY_ALLOW_UNRESOLVED": "true",
        },
        resolves={"proxy-only.example": None},
    )

    response = await outbound.get("https://proxy-only.example/")

    assert response.body == b"via proxy"


async def test_without_pinning_an_unresolvable_name_is_still_refused_unless_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Turning pinning off alone does not open the unresolved-name gap."""
    recorder = Recorder()
    outbound, _ = client(
        monkeypatch,
        recorder,
        env={
            "HTTPS_PROXY": PROXY,
            "MENAGERIST_HTTP_PROXY_PIN_ADDRESSES": "false",
        },
        resolves={"proxy-only.example": None},
    )

    with pytest.raises(OutboundHttpError):
        await outbound.get("https://proxy-only.example/")


async def test_the_proxy_is_asked_to_connect_to_the_checked_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Behind a proxy the request names the vetted address and keeps the real host."""
    recorder = Recorder()
    outbound, _ = client(monkeypatch, recorder, env={"HTTPS_PROXY": PROXY})

    await outbound.get("https://example.com:8443/a")

    (request,) = recorder.requests
    assert request.url.host == PUBLIC
    assert request.headers["host"] == "example.com:8443"
    assert request.extensions["sni_hostname"] == "example.com"


async def test_with_pinning_off_the_proxy_gets_the_host_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With pinning off the proxy receives the name and resolves it itself."""
    recorder = Recorder()
    outbound, _ = client(
        monkeypatch,
        recorder,
        env={
            "HTTPS_PROXY": PROXY,
            "MENAGERIST_HTTP_PROXY_PIN_ADDRESSES": "false",
        },
    )

    await outbound.get("https://example.com/a")

    (request,) = recorder.requests
    assert request.url.host == "example.com"


async def test_a_redirect_is_checked_and_proxied_like_the_first_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A redirect is checked and proxied like the first request."""
    recorder = Recorder()

    def transport(proxy: str) -> httpx2.AsyncBaseTransport:
        """Redirect once, to a host that resolves privately."""
        recorder.proxies.append(proxy)
        return httpx2.MockTransport(
            lambda r: httpx2.Response(
                302, headers={"location": "https://internal.example/"}
            )
        )

    outbound, _ = client(
        monkeypatch,
        recorder,
        env={"HTTPS_PROXY": PROXY},
        resolves={"internal.example": ["10.0.0.8"]},
    )
    outbound._proxy_transport = transport

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get("https://example.com/")

    assert caught.value.failure is OutboundFailure.BLOCKED_ADDRESS
    assert recorder.proxies == [PROXY]


async def test_the_proxy_url_and_its_password_are_never_in_an_error() -> None:
    """The proxy URL and its password are never in an error."""

    def broken(proxy: str) -> httpx2.AsyncBaseTransport:
        """Fail the way an unreachable proxy does."""

        def handler(request: httpx2.Request) -> httpx2.Response:
            """Handler."""
            raise httpx2.ConnectError(f"cannot reach {proxy}")

        return httpx2.MockTransport(handler)

    async def resolver(host: str, port: int) -> list[str]:
        """Resolver."""
        return [PUBLIC]

    settings = OutboundHttpSettings(HTTPS_PROXY=PROXY)
    outbound = HttpxOutboundHttp(
        settings,
        version="1",
        service=OutboundService.TMDB,
        resolver=resolver,
        proxy_transport=broken,
    )

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get("https://example.com/")

    assert caught.value.failure is OutboundFailure.NETWORK
    assert "secret" not in str(caught.value)
    assert "secret" not in repr(settings)


@pytest.mark.parametrize(
    ("host", "no_proxy", "bypassed"),
    [
        ("example.com", "", False),
        ("example.com", "example.com", True),
        ("api.example.com", "example.com", True),
        ("api.example.com", ".example.com", True),
        ("notexample.com", "example.com", False),
        ("Example.COM", "EXAMPLE.com", True),
        ("example.com", "other.example, example.com", True),
        ("example.com", "*", True),
        ("example.com", " , ,", False),
        ("10.1.2.3", "10.0.0.0/8", True),
        ("11.1.2.3", "10.0.0.0/8", False),
        ("10.1.2.3", "10.1.2.3", True),
        ("::1", "::1", True),
        ("::1", "[::1]", False),
        ("example.com", "10.0.0.0/8", False),
        ("10.1.2.3", "not a network", False),
    ],
)
def test_no_proxy_matching(host: str, no_proxy: str, bypassed: bool) -> None:
    """NO_PROXY matches names, domains, addresses and ranges."""
    assert bypasses_proxy(host, no_proxy) is bypassed


def test_the_default_proxy_transport_is_a_real_http_transport() -> None:
    """The default proxy transport is a real http transport."""
    from app.platform.outbound_http import _proxy_transport

    assert isinstance(_proxy_transport("http://proxy:3128"), httpx2.AsyncHTTPTransport)


def test_the_proxy_settings_read_the_standard_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The proxy settings read the standard names, upper or lower case."""
    monkeypatch.setenv("HTTP_PROXY", f" {PROXY} ")
    monkeypatch.setenv("https_proxy", "https://proxy.example")
    monkeypatch.setenv("no_proxy", "localhost,.internal")

    settings = OutboundHttpSettings()

    assert settings.http_proxy is not None
    assert settings.http_proxy.get_secret_value() == PROXY
    assert settings.https_proxy is not None
    assert settings.https_proxy.get_secret_value() == "https://proxy.example"
    assert settings.no_proxy == "localhost,.internal"
    assert "secret" not in repr(settings)


def test_no_proxy_is_the_default() -> None:
    """No proxy is the default."""
    settings = OutboundHttpSettings()

    assert (settings.http_proxy, settings.https_proxy, settings.no_proxy) == (
        None,
        None,
        "",
    )


def test_an_empty_proxy_means_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty proxy means none."""
    monkeypatch.setenv("HTTPS_PROXY", "  ")

    assert OutboundHttpSettings().https_proxy is None


@pytest.mark.parametrize(
    "value", ["ftp://proxy:21", "proxy:3128", "not a url", "http://", "http://h:abc"]
)
def test_a_proxy_that_is_not_a_web_address_is_refused(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """A proxy that is not a web address is refused."""
    monkeypatch.setenv("HTTP_PROXY", value)

    with pytest.raises(ValidationError):
        OutboundHttpSettings()


def test_the_prefixed_names_win_over_the_standard_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The MENAGERIST_ names win over the standard ones."""
    monkeypatch.setenv("HTTP_PROXY", "http://standard:1")
    monkeypatch.setenv("MENAGERIST_HTTP_PROXY", "http://prefixed:2")
    monkeypatch.setenv("HTTPS_PROXY", "http://standard:1")
    monkeypatch.setenv("MENAGERIST_HTTPS_PROXY", "http://prefixed:3")
    monkeypatch.setenv("NO_PROXY", "standard.example")
    monkeypatch.setenv("MENAGERIST_NO_PROXY", "prefixed.example")

    settings = OutboundHttpSettings()

    assert settings.http_proxy is not None
    assert settings.http_proxy.get_secret_value() == "http://prefixed:2"
    assert settings.https_proxy is not None
    assert settings.https_proxy.get_secret_value() == "http://prefixed:3"
    assert settings.no_proxy == "prefixed.example"


def test_an_empty_prefixed_name_turns_off_an_inherited_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty MENAGERIST_ name turns off a proxy inherited from the environment."""
    monkeypatch.setenv("HTTP_PROXY", PROXY)
    monkeypatch.setenv("HTTPS_PROXY", PROXY)
    monkeypatch.setenv("MENAGERIST_HTTP_PROXY", "")
    monkeypatch.setenv("MENAGERIST_HTTPS_PROXY", "")

    settings = OutboundHttpSettings()

    assert (settings.http_proxy, settings.https_proxy) == (None, None)


UNROUTABLE = "2606:4700:4700::1111"


def proxied(
    handler: Callable[[httpx2.Request], httpx2.Response],
    addresses: list[str],
) -> HttpxOutboundHttp:
    """A client behind a proxy whose tunnels are answered by `handler`."""

    async def resolver(host: str, port: int) -> list[str]:
        """Resolver."""
        return addresses

    return HttpxOutboundHttp(
        OutboundHttpSettings(HTTPS_PROXY=PROXY),
        version="1",
        service=OutboundService.TMDB,
        resolver=resolver,
        proxy_transport=lambda proxy: httpx2.MockTransport(handler),
    )


async def test_an_address_the_proxy_cannot_reach_is_followed_by_the_next() -> None:
    """The proxy refusing a tunnel to an IPv6 address does not end the request."""
    tried: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        """Refuse the IPv6 address the way a proxy with no IPv6 route does."""
        tried.append(request.url.host)
        if request.url.host == UNROUTABLE:
            raise httpx2.ProxyError("502 Bad Gateway")
        return httpx2.Response(200, content=b"reached")

    outbound = proxied(handler, [UNROUTABLE, PUBLIC])

    response = await outbound.get("https://example.com/")

    assert response.body == b"reached"
    assert tried == [UNROUTABLE, PUBLIC]


async def test_every_address_refused_by_the_proxy_is_tried_once_then_fails() -> None:
    """When no address works the request fails, after each was tried once."""
    tried: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        """Refuse every tunnel."""
        tried.append(request.url.host)
        raise httpx2.ProxyError("502 Bad Gateway")

    outbound = proxied(handler, [UNROUTABLE, PUBLIC])

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get("https://example.com/")

    assert caught.value.failure is OutboundFailure.NETWORK
    assert tried == [UNROUTABLE, PUBLIC]


async def test_a_proxy_that_does_not_answer_is_not_asked_again_for_each_address() -> (
    None
):
    """Another address would meet the same dead proxy, so there is one attempt."""
    tried: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        """The proxy cannot be reached."""
        tried.append(request.url.host)
        raise httpx2.ConnectError("cannot reach the proxy")

    outbound = proxied(handler, [UNROUTABLE, PUBLIC])

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get("https://example.com/")

    assert caught.value.failure is OutboundFailure.NETWORK
    assert tried == [UNROUTABLE]


async def test_a_proxy_that_is_too_slow_to_answer_is_a_timeout_after_one_attempt() -> (
    None
):
    """A connect timeout to the proxy is reported as a timeout, without retrying."""
    tried: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        """The proxy does not answer in time."""
        tried.append(request.url.host)
        raise httpx2.ConnectTimeout("too slow")

    outbound = proxied(handler, [UNROUTABLE, PUBLIC])

    with pytest.raises(OutboundHttpError) as caught:
        await outbound.get("https://example.com/")

    assert caught.value.failure is OutboundFailure.TIMEOUT
    assert tried == [UNROUTABLE]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ([], []),
        (["1.1.1.1"], ["1.1.1.1"]),
        (
            ["2606:4700::1", "2606:4700::2", "1.1.1.1"],
            ["2606:4700::1", "1.1.1.1", "2606:4700::2"],
        ),
        (
            ["1.1.1.1", "2606:4700::1", "1.0.0.1"],
            ["1.1.1.1", "2606:4700::1", "1.0.0.1"],
        ),
        (["2606:4700::1", "2606:4700::2"], ["2606:4700::1", "2606:4700::2"]),
    ],
)
def test_addresses_alternate_between_families_starting_with_the_first_seen(
    given: list[str], expected: list[str]
) -> None:
    """One family with many unreachable addresses cannot starve the other."""
    assert _alternating_families(given) == expected


async def test_an_ipv4_address_is_tried_after_one_ipv6_not_after_all_of_them() -> None:
    """Behind a proxy with no IPv6 route, IPv4 is reached on the second attempt."""
    tried: list[str] = []
    many_v6 = [f"2606:4700:4700::{n:x}" for n in range(1, 9)]

    def handler(request: httpx2.Request) -> httpx2.Response:
        """Refuse every IPv6 address."""
        tried.append(request.url.host)
        if ":" in request.url.host:
            raise httpx2.ProxyError("502 Bad Gateway")
        return httpx2.Response(200, content=b"reached")

    outbound = proxied(handler, [*many_v6, PUBLIC])

    await outbound.get("https://example.com/")

    assert tried == [many_v6[0], PUBLIC]

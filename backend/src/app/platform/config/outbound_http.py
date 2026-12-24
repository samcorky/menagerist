import re
from functools import lru_cache
from typing import Annotated, ClassVar
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._types import ByteLimit, Duration, within

# Printable ASCII only, and none of the characters that would end the User-Agent
# comment early or start another one.
_HEADER_SAFE = re.compile(r"[ -~]*")
_FORBIDDEN_IN_HEADER_TEXT = "();"
MAX_CONTACT_LENGTH = 200
MAX_NOTE_LENGTH = 100
# A dotted name that is not an IP address, with an optional port.
_TRUSTED_HOST = re.compile(
    r"(?!\d+(\.\d+){3}(:|$))[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?"
)
_PROXY_SCHEMES = frozenset({"http", "https"})


class OutboundHttpSettings(
    MenageristBaseSettings, group="http", label="Outbound requests"
):
    """How Menagerist behaves when it calls out to other web services."""

    retired: ClassVar[dict[str, str]] = {
        "connect_timeout_seconds": "connect_timeout",
        "read_timeout_seconds": "read_timeout",
        "total_timeout_seconds": "total_timeout",
    }

    contact: str = Field(
        default="",
        description=(
            "An email address or web address added to the User-Agent of every "
            + "outbound request, so a service that throttles this instance can reach "
            + "you. Empty sends no contact. Plain text only: no brackets or "
            + "semicolons."
        ),
    )
    user_agent_note: str = Field(
        default="",
        description=(
            "A short note added to the User-Agent of every outbound request after "
            + "the contact, for example `self-hosted`. Empty adds nothing. Plain "
            + "text only: no brackets or semicolons."
        ),
    )
    http_proxy: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("MENAGERIST_HTTP_PROXY", "HTTP_PROXY"),
        description=(
            "Proxy for outbound `http://` requests, as `http://host:port` with "
            + "optional `user:password@`. Empty uses none, even when the standard "
            + "`HTTP_PROXY` is set, which this overrides."
        ),
    )
    https_proxy: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("MENAGERIST_HTTPS_PROXY", "HTTPS_PROXY"),
        description=(
            "Proxy for outbound `https://` requests, as `http://host:port` with "
            + "optional `user:password@`. Empty uses none, even when the standard "
            + "`HTTPS_PROXY` is set, which this overrides."
        ),
    )
    no_proxy: str = Field(
        default="",
        validation_alias=AliasChoices("MENAGERIST_NO_PROXY", "NO_PROXY"),
        max_length=1000,
        description=(
            "Comma-separated host names, domains (`example.com` also matches its "
            + "subdomains), IP addresses and network ranges that skip the proxy, "
            + "or `*` for all. Overrides the standard `NO_PROXY`."
        ),
    )
    http_proxy_pin_addresses: bool = Field(
        default=True,
        validation_alias=AliasChoices("MENAGERIST_HTTP_PROXY_PIN_ADDRESSES"),
        description=(
            "Connect through the proxy to the address Menagerist checked, keeping the "
            + "real host name for `Host` and the certificate, so a name cannot answer "
            + "one way here and another to the proxy. A name this host cannot resolve "
            + "is then refused. Turn off only if your proxy filters by host name and "
            + "refuses an address; the proxy must then block internal networks itself."
        ),
    )
    http_proxy_allow_unresolved: bool = Field(
        default=False,
        validation_alias=AliasChoices("MENAGERIST_HTTP_PROXY_ALLOW_UNRESOLVED"),
        description=(
            "Only when `MENAGERIST_HTTP_PROXY_PIN_ADDRESSES` is off: let a name this "
            + "host cannot resolve go to the proxy, for a network where only the "
            + "proxy has working DNS. The proxy must then refuse internal addresses "
            + "itself."
        ),
    )
    trusted_hosts: str = Field(
        default="",
        max_length=1000,
        description=(
            "Comma-separated exact host names, optionally with a port "
            + "(`ollama,books.lan:8080`), that an administrator-configured service "
            + "may resolve to a private address (10.0.0.0/8, 172.16.0.0/12, "
            + "192.168.0.0/16 or fc00::/7). No wildcards or subdomain matching, and "
            + "a URL a person types or imports never gets the allowance. Loopback, "
            + "link-local (including cloud metadata), multicast and unspecified "
            + "addresses are always refused. A trusted name is only as safe as the "
            + "DNS that answers for it, and a public address that loops back into "
            + "your network (NAT hairpinning) cannot be detected here. Empty trusts "
            + "nothing."
        ),
    )
    connect_timeout: Annotated[
        Duration,
        within("0.001 s", "120 s"),
        Field(
            description=(
                "How long to wait for a connection to an outbound service, written as "
                + "a time such as 5 s. Up to 120 s."
            ),
        ),
    ] = "5 s"
    read_timeout: Annotated[
        Duration,
        within("0.001 s", "300 s"),
        Field(
            description=(
                "How long to wait for each part of an outbound service's reply, "
                + "written as a time such as 10 s. Up to 5 min."
            ),
        ),
    ] = "10 s"
    total_timeout: Annotated[
        Duration,
        within("0.001 s", "600 s"),
        Field(
            description=(
                "How long a whole outbound request may take, redirects included, so a "
                + "reply that trickles in cannot hold it open, written as a time such "
                + "as 30 s. Up to 10 min."
            ),
        ),
    ] = "30 s"
    max_response_bytes: ByteLimit = Field(
        default=2 * 1024 * 1024,
        ge=1024,
        description=(
            "Largest reply accepted from an outbound service unless the caller asks "
            + "for a smaller one, written as a size such as 2 MiB. A plain number "
            + "is bytes."
        ),
    )

    @field_validator("contact")
    @classmethod
    def _contact_is_header_safe(cls, value: str) -> str:
        return _header_safe(value, MAX_CONTACT_LENGTH)

    @field_validator("user_agent_note")
    @classmethod
    def _note_is_header_safe(cls, value: str) -> str:
        return _header_safe(value, MAX_NOTE_LENGTH)

    @field_validator("trusted_hosts")
    @classmethod
    def _trusted_hosts_are_exact_names(cls, value: str) -> str:
        entries = [entry.strip().lower() for entry in value.split(",")]
        entries = [entry for entry in entries if entry]
        for entry in entries:
            if not _TRUSTED_HOST.fullmatch(entry):
                message = (
                    f"{entry!r} must be an exact host name, optionally with a port: "
                    + "no wildcards, schemes, paths or addresses"
                )
                raise ValueError(message)
        return ",".join(entries)

    @property
    def trusted_host_entries(self) -> frozenset[str]:
        """The trusted `host` or `host:port` entries, lower-case."""
        return frozenset(entry for entry in self.trusted_hosts.split(",") if entry)

    @field_validator("http_proxy", "https_proxy")
    @classmethod
    def _proxy_is_a_web_address(cls, value: SecretStr | None) -> SecretStr | None:
        text = value.get_secret_value().strip() if value else ""
        if not text:
            return None
        try:
            parts = urlsplit(text)
            usable = parts.scheme in _PROXY_SCHEMES and bool(parts.hostname)
            _ = parts.port  # raises for a port that is not a number
        except ValueError:
            usable = False
        if not usable:
            message = "must be an http:// or https:// address with a host"
            raise ValueError(message)
        return SecretStr(text)


def _header_safe(value: str, max_length: int) -> str:
    text = value.strip()
    if (
        len(text) > max_length
        or not _HEADER_SAFE.fullmatch(text)
        or any(char in text for char in _FORBIDDEN_IN_HEADER_TEXT)
    ):
        message = (
            f"must be at most {max_length} printable ASCII characters "
            + "with no brackets or semicolons"
        )
        raise ValueError(message)
    return text


@lru_cache(maxsize=1)
def get_outbound_http_settings() -> OutboundHttpSettings:
    """Return the cached outbound HTTP settings."""
    return OutboundHttpSettings()

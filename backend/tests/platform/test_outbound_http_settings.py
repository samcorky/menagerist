import pytest
from pydantic import ValidationError

from app.platform.config.outbound_http import (
    MAX_CONTACT_LENGTH,
    MAX_NOTE_LENGTH,
    OutboundHttpSettings,
    get_outbound_http_settings,
)


def test_the_defaults_send_no_contact_and_bound_every_request() -> None:
    """The defaults send no contact and bound every request."""
    settings = OutboundHttpSettings()

    assert settings.contact == ""
    assert settings.user_agent_note == ""
    assert settings.connect_timeout_seconds == 5.0
    assert settings.read_timeout_seconds == 10.0
    assert settings.max_response_bytes == 2 * 1024 * 1024


def test_the_contact_is_read_from_its_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The contact is read from its environment variable."""
    monkeypatch.setenv("MENAGERIST_HTTP_CONTACT", "  me@example.com ")

    assert OutboundHttpSettings().contact == "me@example.com"


@pytest.mark.parametrize(
    "contact",
    [
        "a\r\nX-Injected: 1",
        "tab\there",
        "café@example.com",
        "me (at) example.com",
        "me; other",
        "x" * (MAX_CONTACT_LENGTH + 1),
    ],
)
def test_a_contact_that_could_break_the_header_is_refused(contact: str) -> None:
    """A contact that could break the header is refused."""
    with pytest.raises(ValidationError):
        OutboundHttpSettings(contact=contact)


@pytest.mark.parametrize(
    "limits",
    [
        {"connect_timeout_seconds": 0},
        {"read_timeout_seconds": 301},
        {"max_response_bytes": 10},
    ],
)
def test_limits_outside_their_range_are_refused(limits: dict[str, float]) -> None:
    """Limits outside their range are refused."""
    with pytest.raises(ValidationError):
        OutboundHttpSettings(**limits)  # type: ignore[arg-type]


def test_the_settings_are_cached() -> None:
    """The settings are cached."""
    assert get_outbound_http_settings() is get_outbound_http_settings()


def test_the_note_is_read_from_its_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The note is read from its environment variable."""
    monkeypatch.setenv("MENAGERIST_HTTP_USER_AGENT_NOTE", " self-hosted ")

    assert OutboundHttpSettings().user_agent_note == "self-hosted"


@pytest.mark.parametrize(
    "note",
    [
        "a\r\nX-Injected: 1",
        "tab\there",
        "caf\u00e9",
        "self (hosted)",
        "a; b",
        "x" * (MAX_NOTE_LENGTH + 1),
    ],
)
def test_a_note_that_could_break_the_header_is_refused(note: str) -> None:
    """A note that could break the header is refused."""
    with pytest.raises(ValidationError):
        OutboundHttpSettings(user_agent_note=note)


def test_a_note_of_the_longest_allowed_length_is_accepted() -> None:
    """A note of the longest allowed length is accepted."""
    note = "x" * MAX_NOTE_LENGTH

    assert OutboundHttpSettings(user_agent_note=note).user_agent_note == note


def test_proxy_pinning_is_on_and_unresolved_names_are_refused_by_default() -> None:
    """The safer choice is the default for both proxy settings."""
    settings = OutboundHttpSettings()

    assert settings.http_proxy_pin_addresses is True
    assert settings.http_proxy_allow_unresolved is False
    assert settings.total_timeout_seconds == 30.0


def test_the_total_timeout_must_be_positive_and_bounded() -> None:
    """A zero or huge deadline is refused."""
    for value in (0, 601):
        with pytest.raises(ValidationError):
            OutboundHttpSettings(total_timeout_seconds=value)


def test_response_limit_reads_a_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reply limit takes `512 KiB` as well as a plain byte count."""
    monkeypatch.setenv("MENAGERIST_HTTP_MAX_RESPONSE_BYTES", "512 KiB")
    assert OutboundHttpSettings().max_response_bytes == 512 * 1024
    monkeypatch.setenv("MENAGERIST_HTTP_MAX_RESPONSE_BYTES", "4096")
    assert OutboundHttpSettings().max_response_bytes == 4096

"""Terminal output: ASCII glyphs, NO_COLOR and FORCE_COLOR, safe plain and JSON."""

import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from rich.console import Console

from app.modules.identity.adapters.cli import rich_views
from app.platform import cli_output, cli_rich
from app.platform.cli_output import OutputFormat, emit, set_format

pytestmark = pytest.mark.fast

type Renderer = Callable[[Console, Any], None]


def _ascii_console() -> tuple[Console, io.BytesIO]:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
    return Console(file=stream, width=100, highlight=False, color_system=None), raw


def _draw(renderer: Renderer, value: object) -> str:
    stream = io.StringIO()
    renderer(Console(file=stream, width=110, highlight=False), value)
    return stream.getvalue()


def _ascii_draw(renderer: Renderer, value: object) -> str:
    console, raw = _ascii_console()
    renderer(console, value)
    console.file.flush()
    return raw.getvalue().decode("ascii")


def test_glyphs_have_ascii_stand_ins() -> None:
    """A console that cannot encode a glyph gets a stand-in instead of an error."""
    console, _raw = _ascii_console()
    assert [cli_rich.glyph(console, name) for name in ("ok", "fail", "arrow")] == [
        "+",
        "x",
        "->",
    ]
    unicode = Console(file=io.StringIO(), width=80)
    assert cli_rich.glyph(unicode, "ok") == "✓"


def test_a_result_panel_draws_on_an_ascii_only_console() -> None:
    """Long text is folded, never cut with an ellipsis the console cannot encode."""
    out = _ascii_draw(
        lambda console, value: console.print(
            cli_rich.result_panel(console, value, severity="fail")
        ),
        "x" * 300,
    )
    assert out.startswith("+")
    assert "x" * 50 in out


def test_no_color_keeps_the_layout_and_drops_the_colour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NO_COLOR (https://no-color.org) turns colour off, not the tables."""
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    console = cli_rich.make_console()
    assert console.no_color
    monkeypatch.setenv("NO_COLOR", "0")
    assert not cli_rich.make_console().no_color


def test_force_color_draws_for_a_terminal_even_when_piped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FORCE_COLOR keeps Rich when stdout is not a terminal; 0 leaves it off."""
    monkeypatch.setattr("sys.stdout", io.StringIO())
    monkeypatch.delenv("TERM", raising=False)
    set_format(OutputFormat.AUTO)
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert cli_output.resolved_format() is OutputFormat.RICH
    assert cli_rich.make_console().is_terminal
    monkeypatch.setenv("FORCE_COLOR", "0")
    assert cli_output.resolved_format() is OutputFormat.PLAIN


class _Cp1252(io.StringIO):
    """Stands in for a Windows console stream that only knows cp1252."""

    encoding = "cp1252"


def test_json_is_escaped_when_the_console_cannot_encode_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Still valid JSON, with the character escaped, instead of a crash."""
    stream = _Cp1252()
    monkeypatch.setattr("sys.stdout", stream)
    set_format(OutputFormat.JSON)
    emit({"name": "Zoë ✓"})
    out = stream.getvalue()
    assert "\\u2713" in out
    assert json.loads(out) == {"name": "Zoë ✓"}


def test_json_keeps_characters_the_console_can_show(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing is escaped when the console can show it."""
    stream = _Cp1252()
    monkeypatch.setattr("sys.stdout", stream)
    set_format(OutputFormat.JSON)
    emit({"name": "Zoë"})
    assert '"Zoë"' in stream.getvalue()


def test_plain_text_replaces_what_the_console_cannot_encode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stand-in instead of a crash; the rest of the line is kept."""
    stream = _Cp1252()
    monkeypatch.setattr("sys.stdout", stream)
    set_format(OutputFormat.PLAIN)
    emit({"message": "Done ✓ for Zoë"})
    assert stream.getvalue().strip() == "Done ? for Zoë"


def test_an_unknown_console_encoding_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An encoding Python does not know is not second-guessed."""

    class _Odd(io.StringIO):
        encoding = "no-such-encoding"

    stream = _Odd()
    monkeypatch.setattr("sys.stdout", stream)
    set_format(OutputFormat.PLAIN)
    emit({"message": "Done ✓"})
    assert stream.getvalue().strip() == "Done ✓"


def test_times_read_as_on_the_web_app() -> None:
    """Relative, and `missing` or a dash when there is none."""
    console = Console(file=io.StringIO())
    an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert cli_rich.when_text(console, an_hour_ago).plain == "about 1 hour ago"
    assert cli_rich.when_text(console, None, missing="never").plain == "never"
    assert cli_rich.when_text(console, None).plain == "—"
    assert cli_rich.when_text(console, 5).plain == "5"


ACCOUNTS = [
    {
        "username": "sam",
        "display_name": "Sam",
        "role": "admin",
        "status": "active",
        "last_login_at": None,
        "locked_until": None,
        "id": "1",
    },
    {
        "username": "mia",
        "display_name": "Mia",
        "role": "member",
        "status": "disabled",
        "last_login_at": "2020-01-01T00:00:00+00:00",
        "locked_until": "2999-01-01T00:00:00+00:00",
        "id": "2",
    },
]


def test_accounts_show_roles_status_and_locks() -> None:
    """Role and status as words, a lock noted, a first sign-in still to come."""
    out = _draw(rich_views.render_accounts, ACCOUNTS)
    assert "admin" in out
    assert "disabled" in out
    assert "locked" in out
    assert "never" in out
    assert "years ago" in out
    assert "No accounts yet." in _draw(rich_views.render_accounts, [])
    assert "No locked accounts." in _draw(rich_views.render_locked_accounts, [])
    assert "Locked accounts" in _draw(rich_views.render_locked_accounts, ACCOUNTS)


def test_tokens_word_expiry_as_the_token_page_does() -> None:
    """Never, soon, expired; permissions listed; the ID dimmed."""
    soon = (datetime.now(UTC) + timedelta(days=3, hours=1)).isoformat()
    rows = [
        {
            "name": "prometheus",
            "grants": "system:metrics:read",
            "created_at": "2020-01-01T00:00:00+00:00",
            "last_used_at": None,
            "expires_at": "never",
            "id": "a",
        },
        {
            "name": "ci",
            "grants": "a:b, c:d",
            "created_at": "2020-01-01T00:00:00+00:00",
            "last_used_at": None,
            "expires_at": soon,
            "id": "b",
        },
        {
            "name": "old",
            "grants": "a:b",
            "created_at": "2020-01-01T00:00:00+00:00",
            "last_used_at": None,
            "expires_at": "2020-02-01T00:00:00+00:00",
            "id": "c",
        },
    ]
    out = _draw(rich_views.render_tokens("Tokens for sam"), rows)
    assert "Tokens for sam" in out
    assert "Never expires" in out
    assert "Expires in 3 days" in out
    assert "Expired" in out
    assert "c:d" in out
    assert "No tokens." in _draw(rich_views.render_tokens("t"), [])


def test_a_new_token_is_shown_once_with_a_warning() -> None:
    """The token and the copy-it-now warning; a file write names the file."""
    result = {
        "name": "prometheus",
        "id": "a",
        "grants": ["system:metrics:read"],
        "expires_at": None,
        "token": "mnst_example",
        "message": "Copy the token now.",
    }
    out = _draw(rich_views.render_new_token, result)
    assert "mnst_example" in out
    assert "will not be shown again" in out
    written = result | {"message": "Token written to t."}
    del written["token"]
    out = _draw(rich_views.render_new_token, written)
    assert "Token written to t." in out
    assert "mnst_" not in out


def test_sessions_show_who_where_and_when() -> None:
    """Account, device, address and times."""
    rows = [
        {
            "username": "mia",
            "device": None,
            "address": "192.0.2.7",
            "started_at": "2020-01-01T00:00:00+00:00",
            "last_seen_at": "2020-01-01T00:00:00+00:00",
            "id": "s",
        }
    ]
    out = _draw(rich_views.render_sessions("Sessions"), rows)
    assert "192.0.2.7" in out
    assert "mia" in out
    assert "No active sessions." in _draw(rich_views.render_sessions("s"), [])


def test_every_view_draws_on_an_ascii_only_console() -> None:
    """No glyph or ellipsis the console cannot encode, in any identity view."""
    token = {
        "name": "t",
        "grants": "a:b",
        "created_at": "2020-01-01T00:00:00+00:00",
        "last_used_at": None,
        "expires_at": "never",
        "id": "01a2b3c4-0000-7000-8000-000000000001",
    }
    session = {
        "username": "mia",
        "device": None,
        "address": None,
        "started_at": None,
        "last_seen_at": None,
        "id": "01a2b3c4-0000-7000-8000-000000000001",
    }
    new_token = {
        "name": "t",
        "id": "a",
        "grants": ["a:b"],
        "expires_at": None,
        "token": "mnst_x",
        "message": "m",
    }
    assert "locked" in _ascii_draw(rich_views.render_accounts, ACCOUNTS)
    tokens = _ascii_draw(rich_views.render_tokens("t"), [token])
    assert "Never" in tokens
    assert "01a2b3c4-0000-7000-8000-000000000001" in tokens
    assert "mia" in _ascii_draw(rich_views.render_sessions("s"), [session])
    assert "shown again" in _ascii_draw(rich_views.render_new_token, new_token)

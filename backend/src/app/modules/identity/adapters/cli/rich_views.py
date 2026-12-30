"""How the `identity` commands' results look on a terminal.

Plain and JSON output stay generic; these draw the same rows for people.
"""

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.text import Text

from app.platform import cli_rich
from app.platform.relative_time import describe_expiry, expires_soon

if TYPE_CHECKING:
    from rich.console import Console

type Rows = Sequence[Mapping[str, Any]]

_ROLE_COLOURS = {"admin": "magenta", "member": "cyan"}


def _dim(value: object) -> Text:
    return Text(str(value), style="dim")


def render_accounts(console: Console, rows: Rows) -> None:
    """Accounts with their role and status as coloured tags."""
    _accounts(console, rows, title="Accounts", empty="No accounts yet.")


def render_locked_accounts(console: Console, rows: Rows) -> None:
    """Only the locked accounts, as `account list --locked` asks."""
    _accounts(console, rows, title="Locked accounts", empty="No locked accounts.")


def _accounts(console: Console, rows: Rows, *, title: str, empty: str) -> None:
    if not rows:
        console.print(Text(empty, style="dim italic"))
        return
    drawn = cli_rich.table(
        "Username", "Name", "Role", "Status", "Last sign-in", title=title
    )
    for row in rows:
        status = (
            cli_rich.tag("active", "green")
            if row["status"] == "active"
            else cli_rich.tag("disabled", "red")
        )
        if row["locked_until"] is not None:
            status.append("  locked", "bold yellow")
        drawn.add_row(
            Text(row["username"], style="bold"),
            row["display_name"],
            cli_rich.tag(row["role"], _ROLE_COLOURS.get(row["role"], "white")),
            status,
            cli_rich.when_text(console, row["last_login_at"], missing="never"),
        )
    console.print(drawn)


def _expiry(expires_at: object) -> Text:
    """Worded as the token page words it; soon in yellow, expired in red."""
    moment = None if expires_at in (None, "never") else str(expires_at)
    words = describe_expiry(moment)
    if moment is None:
        return _dim(words)
    if words == "Expired":
        return Text(words, style="red")
    return Text(words, style="yellow" if expires_soon(moment) else "")


def render_tokens(title: str) -> cli_rich.RichRenderer:
    """An account's tokens: permissions as tags, expiry worded as on the web app."""

    def render(console: Console, rows: Rows) -> None:
        if not rows:
            console.print(Text("No tokens.", style="dim italic"))
            return
        drawn = cli_rich.table(
            "Name",
            "Permissions",
            "Created",
            "Last used",
            "Expires",
            "ID",
            title=title,
            whole=("Name", "Permissions", "ID"),
            lines=True,
        )
        for row in rows:
            drawn.add_row(
                Text(row["name"], style="bold"),
                cli_rich.tags(str(row["grants"]).split(", "), stacked=True),
                cli_rich.when_text(console, row["created_at"]),
                cli_rich.when_text(console, row["last_used_at"], missing="never"),
                _expiry(row["expires_at"]),
                _dim(row["id"]),
            )
        console.print(drawn)

    return render


def render_new_token(console: Console, result: Mapping[str, Any]) -> None:
    """The new token in a panel, with the warning that it is shown only once."""
    facts = cli_rich.facts(
        {
            "Name": Text(result["name"], style="bold"),
            "Permissions": cli_rich.tags(list(result["grants"]), stacked=True),
            "Expires": _expiry(result["expires_at"]),
            "ID": _dim(result["id"]),
        }
    )
    if "token" not in result:
        console.print(
            cli_rich.result_panel(console, str(result["message"]), body=facts)
        )
        return
    warning = Text.assemble(
        (f"{cli_rich.glyph(console, 'warn')} ", "bold yellow"),
        ("Copy it now: it will not be shown again.", "yellow"),
    )
    console.print(
        Panel.fit(
            Group(
                Text.assemble(
                    (f"{cli_rich.glyph(console, 'ok')} ", "bold green"),
                    ("Token created", "bold"),
                ),
                Text(),
                Text(result["token"], style="bold"),
                Text(),
                warning,
                Text(),
                facts,
            ),
            title="identity token create",
            title_align="left",
            border_style="green",
            box=box.ROUNDED,
            padding=(0, 2),
        )
    )


def render_sessions(title: str) -> cli_rich.RichRenderer:
    """Active sessions: who, on what, from where and when."""

    def render(console: Console, rows: Rows) -> None:
        if not rows:
            console.print(Text("No active sessions.", style="dim italic"))
            return
        drawn = cli_rich.table(
            "Account",
            "Device",
            "Address",
            "Started",
            "Last seen",
            "ID",
            title=title,
            whole=("ID",),
        )
        for row in rows:
            drawn.add_row(
                Text(row["username"], style="bold"),
                row["device"] or cli_rich.none_text(console),
                _dim(row["address"] or "-"),
                cli_rich.when_text(console, row["started_at"]),
                cli_rich.when_text(console, row["last_seen_at"]),
                _dim(row["id"]),
            )
        console.print(drawn)

    return render

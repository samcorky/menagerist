"""How a CLI command shows its result: Rich for people, plain for pipes, JSON if asked.

A command returns its result and one handler on the root app (`RESULT_ACTION`, wired
through cyclopts' `result_action`) shows it, so a command cannot forget to, and tests
can call a command and assert on what it returns. A `Report` adds a title, the text for
an empty list, and an exit status. The format is chosen once, by the CLI's global
`--format` / `--json` flag. `auto` (the
default) shows Rich on a terminal and plain text when stdout is piped, redirected or
read by a dumb terminal (FORCE_COLOR keeps Rich); JSON is only ever shown when asked
for. A `Report` may bring its own Rich renderer, and its own plain text, for a result
the generic layouts would not show well.

Plain and JSON never fail on a console that cannot encode a character: JSON is then
written ASCII-escaped and plain text with stand-ins.

Results go to stdout. Logs, progress and errors go to stderr or the logger.
"""

import dataclasses
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from enum import Enum, StrEnum
from pathlib import PurePath
from typing import TYPE_CHECKING, Any
from uuid import UUID

from rich.text import Text

from app.platform import cli_rich
from app.platform.cli_rich import RichRenderer
from app.platform.config.terminal import get_terminal_settings

if TYPE_CHECKING:
    from rich.console import Console

# A command's result: anything made of dataclasses, mappings, sequences and scalars.
type Result = object


class OutputFormat(StrEnum):
    """How results are shown."""

    AUTO = "auto"
    RICH = "rich"
    PLAIN = "plain"
    JSON = "json"


@dataclasses.dataclass(frozen=True, kw_only=True)
class Report:
    """A result with how to show it and the exit status the command finishes with.

    A command may return a bare dict, list or dataclass instead when it needs none of
    that. The exit status follows cyclopts' `__cyclopts_returncode__` protocol.
    """

    value: Result
    title: str | None = None
    empty: str = "Nothing to show."
    exit_code: int = 0
    # How to draw `value` on a terminal, instead of the generic layouts.
    rich: RichRenderer | None = None
    # The plain text to print instead of the generic layouts.
    plain: Callable[[Result], str] | None = None

    def __cyclopts_returncode__(self) -> int:
        """Tell cyclopts which status to exit with."""
        return self.exit_code


_format = OutputFormat.AUTO


def set_format(output_format: OutputFormat) -> None:
    """Choose the format for the rest of this process."""
    global _format
    _format = output_format


def resolved_format() -> OutputFormat:
    """The format in effect: `auto` is Rich on a capable terminal, else plain text."""
    if _format is not OutputFormat.AUTO:
        return _format
    terminal = get_terminal_settings()
    capable = sys.stdout.isatty() and not terminal.is_dumb
    return (
        OutputFormat.RICH if capable or terminal.forced_colour else OutputFormat.PLAIN
    )


def to_data(value: object) -> Any:  # noqa: ANN401 - JSON-shaped data has no static type
    """Turn a result into plain JSON-ready data: dicts, lists and scalars."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: to_data(getattr(value, f.name)) for f in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): to_data(item) for key, item in value.items()}
    if isinstance(value, Enum):
        return to_data(value.value)
    if isinstance(value, (set, frozenset)):
        return sorted((to_data(item) for item in value), key=str)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [to_data(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (UUID, PurePath)):
        return str(value)
    return value


def format_bytes(count: float) -> str:
    """1536 becomes "1.5 KiB", as the web app's `formatSize` writes it.

    Compared as shown, so 1023.99 KiB reads 1.0 MiB; both sides are tested against
    `shared/contracts/sizes.json`.
    """
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    size = float(count)
    index = 0
    while round(size, 1) >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    if index == 0:
        return f"{int(size) if size.is_integer() else size} B"
    return f"{size:.1f} {units[index]}"


def _label(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _is_size(key: str) -> bool:
    return key == "size" or key.endswith(("_bytes", "_size"))


def _is_time(key: str) -> bool:
    return key.endswith(("_at", "_until")) or key in {"cutoff", "created", "started"}


def _when(value: str) -> str:
    """Write an ISO time as `2026-10-28 15:00 UTC`; leave anything else alone."""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    return moment.strftime("%Y-%m-%d %H:%M %Z").strip()


def _cell(console: Console, key: str, value: object) -> Text:
    if _is_time(key) and (value is None or isinstance(value, str)):
        return cli_rich.when_text(console, value)
    if isinstance(value, bool):
        return (
            cli_rich.severity_mark(console, "ok")
            if value
            else cli_rich.none_text(console)
        )
    if value is None:
        return cli_rich.none_text(console)
    if isinstance(value, int) and _is_size(key):
        return Text(format_bytes(value))
    if isinstance(value, list):
        return (
            cli_rich.tags([str(item) for item in value])
            if value
            else cli_rich.none_text(console)
        )
    if isinstance(value, dict):
        return Text(", ".join(f"{_label(k)}: {v}" for k, v in value.items())) or (
            cli_rich.none_text(console)
        )
    return Text(str(value))


def _fields(console: Console, data: Mapping[str, Any]) -> Any:  # noqa: ANN401
    return cli_rich.facts(
        {_label(key): _cell(console, key, value) for key, value in data.items()}
    )


def render_rich(
    console: Console,
    value: Result,
    *,
    title: str | None = None,
    empty: str,
    failed: bool = False,
) -> None:
    """Draw a result: a message panel, a panel of fields, or a table of rows."""
    data = to_data(value)
    if isinstance(data, Mapping):
        details = {k: v for k, v in data.items() if k != "message"}
        if "message" in data:
            console.print(
                cli_rich.result_panel(
                    console,
                    str(data["message"]),
                    severity="fail" if failed else "ok",
                    body=_fields(console, details) if details else None,
                    title=title,
                )
            )
        else:
            console.print(
                cli_rich.result_panel(
                    console,
                    title or "Details",
                    severity="fail" if failed else "info",
                    body=_fields(console, details),
                )
            )
    elif isinstance(data, list) and not data:
        console.print(Text(empty, style="dim italic"))
    elif isinstance(data, list) and all(isinstance(row, Mapping) for row in data):
        columns = list(dict.fromkeys(key for row in data for key in row))
        drawn = cli_rich.table(*(_label(c) for c in columns), title=title)
        for row in data:
            drawn.add_row(*(_cell(console, c, row.get(c)) for c in columns))
        console.print(drawn)
    elif isinstance(data, list):
        for item in data:
            console.print(Text(f"{cli_rich.glyph(console, 'bullet')} {item}"))
    else:
        console.print(Text(str(data)))


def _plain(key: str, value: object) -> str:
    """A value as plain text: yes/no, a dash for nothing, sizes as people write them."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if value is None:
        return "-"
    if isinstance(value, int) and _is_size(key):
        return format_bytes(value)
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) if value else "-"
    if isinstance(value, dict):
        return ", ".join(f"{k}={v}" for k, v in value.items()) or "-"
    return str(value)


def render_text(value: Result, *, title: str | None = None, empty: str) -> str:
    """The result as plain lines, easy to read in a log and to grep.

    A mapping is `key: value` lines (after its message, if it has one), a list of
    records is a header and aligned columns, and a list of plain values is one per line.
    """
    data = to_data(value)
    if isinstance(data, Mapping):
        lines = (
            [str(data["message"])] if "message" in data else ([title] if title else [])
        )
        lines += [
            f"{key}: {_plain(key, item)}"
            for key, item in data.items()
            if key != "message"
        ]
        return "\n".join(lines)
    if isinstance(data, list) and not data:
        return empty
    if isinstance(data, list) and all(isinstance(row, Mapping) for row in data):
        columns = list(dict.fromkeys(key for row in data for key in row))
        grid = [[c.upper() for c in columns]] + [
            [_plain(c, row.get(c)) for c in columns] for row in data
        ]
        widths = [max(len(line[i]) for line in grid) for i in range(len(columns))]
        return "\n".join(
            "  ".join(
                cell.ljust(width) for cell, width in zip(line, widths, strict=True)
            ).rstrip()
            for line in grid
        )
    if isinstance(data, list):
        return "\n".join(str(item) for item in data)
    return str(data)


def render_json(value: Result, *, ascii_only: bool = False) -> str:
    """The result as indented JSON; with `ascii_only`, non-ASCII is escaped."""
    return json.dumps(to_data(value), indent=2, ensure_ascii=ascii_only)


def _encodable(text: str) -> bool:
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return False
    except LookupError:
        return True
    return True


def _safe(text: str) -> str:
    """`text` with the characters stdout cannot encode replaced, so printing works."""
    if _encodable(text):
        return text
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(encoding, errors="replace").decode(encoding)


def _json_out(value: Result) -> str:
    text = render_json(value)
    return text if _encodable(text) else render_json(value, ascii_only=True)


def emit(
    value: Result,
    *,
    title: str | None = None,
    empty: str = "Nothing to show.",
    failed: bool = False,
    rich: RichRenderer | None = None,
    plain: Callable[[Result], str] | None = None,
) -> None:
    """Show a result on stdout in the chosen format."""
    match resolved_format():
        case OutputFormat.JSON:
            print(_json_out(value), flush=True)
        case OutputFormat.RICH:
            console = cli_rich.make_console()
            if rich is not None:
                rich(console, to_data(value))
            else:
                render_rich(console, value, title=title, empty=empty, failed=failed)
        case _:
            text = (
                plain(value)
                if plain is not None
                else render_text(value, title=title, empty=empty)
            )
            print(_safe(text), flush=True)


def emit_result(result: object) -> int:
    """Show whatever a command returned, and give back its exit status.

    A command that returns nothing (`serve`, `worker`) shows nothing.
    """
    if result is None:
        return 0
    if isinstance(result, Report):
        emit(
            result.value,
            title=result.title,
            empty=result.empty,
            failed=bool(result.exit_code),
            rich=result.rich,
            plain=result.plain,
        )
        return result.exit_code
    emit(result)
    return 0


# Show the result, then exit non-zero if the command asked to.
RESULT_ACTION: list[Any] = [emit_result, "sys_exit_if_non_zero_else_return"]

# The same inside the interactive shell, where a failing command must not end it.
SHELL_RESULT_ACTION: list[Any] = [emit_result, "return_none"]

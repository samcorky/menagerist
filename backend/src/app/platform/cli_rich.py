"""The Rich pieces CLI results are drawn with: glyphs, status styles, panels, times.

Every command's terminal output is built from these, so commands look alike. A
console whose encoding cannot show a glyph gets its ASCII stand-in: Rich swaps box
borders on such a console but leaves text alone, so a literal glyph the encoding
lacks would raise `UnicodeEncodeError`.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from rich import box
from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from app.platform.config.terminal import get_terminal_settings
from app.platform.relative_time import format_relative_time

# Each glyph with an ASCII stand-in for a console whose encoding cannot show it.
GLYPHS = {
    "ok": ("✓", "+"),
    "warn": ("!", "!"),
    "fail": ("✗", "x"),
    "info": ("i", "i"),
    "arrow": ("→", "->"),
    "diamond": ("◆", "*"),
    "bullet": ("•", "-"),
    "dash": ("—", "-"),
    "dot": ("·", "|"),
}

# Severity: the glyph and the colour it is shown in.
SEVERITIES = {
    "ok": ("ok", "green"),
    "pass": ("ok", "green"),
    "warn": ("warn", "yellow"),
    "fail": ("fail", "red"),
    "info": ("info", "cyan"),
}

# A function that draws one command's result on a console.
type RichRenderer = Callable[[Console, Any], None]


def make_console() -> Console:
    """A console on stdout as it is now, honouring NO_COLOR and FORCE_COLOR."""
    settings = get_terminal_settings()
    return Console(
        highlight=False,
        no_color=not settings.colour,
        force_terminal=True if settings.forced_colour else None,
    )


def glyph(console: Console, name: str) -> str:
    """The glyph called `name`, or its ASCII stand-in when the console needs it."""
    unicode, ascii_ = GLYPHS[name]
    return ascii_ if console.options.ascii_only else unicode


def severity_mark(console: Console, severity: str) -> Text:
    """The coloured mark for a severity: ✓, !, ✗ or i."""
    name, colour = SEVERITIES[severity]
    return Text(glyph(console, name), style=f"bold {colour}")


def colour_of(severity: str) -> str:
    """The colour a severity is shown in."""
    return SEVERITIES[severity][1]


def none_text(console: Console) -> Text:
    """How a missing value is shown."""
    return Text(glyph(console, "dash"), style="dim")


def when_text(console: Console, value: object, *, missing: str | None = None) -> Text:
    """A time as the web app words it ("about 2 hours ago"); a dash when none."""
    if value is None:
        return Text(missing, style="dim italic") if missing else none_text(console)
    if isinstance(value, (str, datetime)):
        return Text(format_relative_time(value))
    return Text(str(value))


def tag(text: str, colour: str) -> Text:
    """A short coloured word, such as a role or a status."""
    return Text(text, style=f"bold {colour}")


def tags(words: Sequence[str], colour: str = "cyan", *, stacked: bool = False) -> Text:
    """Several words as tags, separated by spaces, or one per line when `stacked`."""
    separator = Text("\n") if stacked else Text("  ")
    return separator.join(Text(word, style=colour) for word in words)


def facts(rows: Mapping[str, RenderableType | str]) -> Table:
    """A two-column grid of names and values, names in cyan."""
    table = Table.grid(padding=(0, 2))
    table.add_column(style="cyan", no_wrap=True)
    table.add_column()
    for name, value in rows.items():
        table.add_row(name, value)
    return table


def result_panel(
    console: Console,
    message: str,
    *,
    severity: str = "ok",
    body: RenderableType | None = None,
    title: str | None = None,
) -> Panel:
    """A message with a mark, and anything to show under it, in a coloured panel."""
    heading = Text.assemble(severity_mark(console, severity), " ", (message, "bold"))
    content: RenderableType = heading if body is None else Group(heading, Text(), body)
    return Panel.fit(
        content,
        title=title,
        title_align="left",
        border_style=colour_of(severity),
        box=box.ROUNDED,
        padding=(0, 2),
    )


def table(
    *columns: str,
    title: str | None = None,
    whole: Sequence[str] = (),
    numbers: Sequence[str] = (),
    lines: bool = False,
) -> Table:
    """The rounded table every list is drawn in.

    Args:
        columns: The column headings.
        title: Shown above the table.
        whole: Columns never wrapped, such as IDs someone will copy.
        numbers: Columns aligned to the right.
        lines: Rule a line between rows, for rows that take several lines.
    """
    drawn = Table(
        title=title,
        title_justify="left",
        title_style="bold",
        box=box.ROUNDED,
        header_style="bold",
        expand=False,
        show_lines=lines,
    )
    # Folded rather than cut short: Rich's "…" would break an ASCII-only console.
    for column in columns:
        drawn.add_column(
            column,
            overflow="fold",
            no_wrap=column in whole,
            justify="right" if column in numbers else "left",
        )
    return drawn

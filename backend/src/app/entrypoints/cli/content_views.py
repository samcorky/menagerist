"""How the `content` commands' plans, imports and exports look on a terminal."""

from typing import TYPE_CHECKING, Any

from rich.text import Text

from app.platform import cli_rich
from app.platform.cli_output import format_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from rich.console import Console

    from app.platform.cli_rich import RichRenderer

# What each kind of thing in a plan is called, in the order they are shown.
_KINDS = {
    "item": "Items",
    "connection": "Connections",
    "item_type": "Item types",
    "relationship_type": "Connection types",
    "preset": "Saved lists and fields",
    "collection": "Collections",
    "view": "Views",
    "cover": "Covers",
}
# What happens to each, and its colour.
_ACTIONS = {
    "create": ("added", "green"),
    "update": ("changed", "cyan"),
    "delete": ("deleted", "red"),
    "unchanged": ("unchanged", "dim"),
    "skip": ("skipped", "dim"),
    "missing": ("missing", "yellow"),
    "conflict": ("clash", "yellow"),
    "ambiguous": ("ambiguous", "yellow"),
}
_STATUS = {
    "uploaded": ("uploaded", "dim", "info"),
    "queued": ("queued", "cyan", "info"),
    "running": ("running", "cyan", "info"),
    "succeeded": ("done", "green", "ok"),
    "failed": ("failed", "red", "fail"),
    "undo_queued": ("undo queued", "yellow", "info"),
    "undoing": ("undoing", "yellow", "info"),
    "undone": ("undone", "magenta", "ok"),
}


def _status(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return _STATUS.get(str(row["status"]), (str(row["status"]), "white", "info"))


def _change_words(counts: Mapping[str, int]) -> list[tuple[str, str]]:
    return [
        (f"{counts[action]} {word}", colour)
        for action, (word, colour) in _ACTIONS.items()
        if counts.get(action)
    ]


def plain_plan(value: object) -> str:
    """The plan as lines, for a pipe or a log."""
    plan: Mapping[str, Any] = value  # type: ignore[assignment]
    changes: Mapping[str, Mapping[str, int]] = plan["changes"]
    lines = [
        f"{label}: " + ", ".join(word for word, _ in _change_words(changes[kind]))
        for kind, label in _KINDS.items()
        if kind in changes
    ]
    if plan.get("files"):
        lines.append(f"Pictures and files: {plan['files']}")
    lines += [f"Cannot import: {reason}" for reason in plan["blockers"]]
    return "\n".join(lines) or "Nothing to import."


def _changes(counts: Mapping[str, int]) -> Text:
    parts: list[tuple[str, str] | str] = []
    for found in _change_words(counts):
        if parts:
            parts.append("  ")
        parts.append(found)
    return Text.assemble(*parts)


def render_plan(console: Console, plan: Mapping[str, Any]) -> None:
    """Each kind of thing the file holds, by what would happen to it."""
    changes: Mapping[str, Mapping[str, int]] = plan["changes"]
    blockers: Sequence[str] = plan["blockers"]
    rows: dict[str, Any] = {
        label: _changes(changes[kind])
        for kind, label in _KINDS.items()
        if kind in changes
    }
    if plan.get("files"):
        rows["Pictures and files"] = str(plan["files"])
    if blockers:
        rows["Cannot import"] = Text("\n".join(blockers), style="red")
    message = (
        "This file cannot be imported"
        if blockers
        else "Nothing to import"
        if not changes
        else "What importing would do"
    )
    console.print(
        cli_rich.result_panel(
            console,
            message,
            severity="fail" if blockers else "info",
            body=cli_rich.facts(rows) if rows else None,
            title="content import",
        )
    )


def _outcome(row: Mapping[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, label in (
        ("items_added", "Items added"),
        ("items_updated", "Items changed"),
        ("items_deleted", "Items deleted"),
        ("connections_added", "Connections added"),
        ("files_added", "Files added"),
        ("files_refused", "Files left out"),
        ("items_removed", "Items removed by the undo"),
    ):
        if row.get(key):
            found[label] = str(row[key])
    return found


def render_import(console: Console, row: Mapping[str, Any]) -> None:
    """One import: its status, what it did or why it failed, and its ID."""
    word, colour, severity = _status(row)
    rows: dict[str, Any] = {
        "File": row["filename"],
        "Status": cli_rich.tag(word, colour),
    }
    if row.get("ahead"):
        rows["Waiting for"] = f"{row['ahead']} imports ahead"
    rows |= _outcome(row)
    for key in ("failure", "undo_failure"):
        if row.get(key):
            rows["Why"] = Text(str(row[key]), style="red")
    rows["ID"] = Text(str(row["id"]), style="dim")
    message = {
        "queued": "Queued for the worker",
        "undo_queued": "Undo queued for the worker",
        "succeeded": "Imported",
        "failed": "The import failed",
        "undone": "Undone",
    }.get(str(row["status"]), f"Import {word}")
    if row.get("undo_failure"):
        severity, message = "fail", "The undo failed"
    console.print(
        cli_rich.result_panel(
            console,
            message,
            severity=severity,
            body=cli_rich.facts(rows),
            title="content import",
        )
    )


def render_imports(title: str) -> RichRenderer:
    """An account's imports, newest first."""

    def render(console: Console, rows: Sequence[Mapping[str, Any]]) -> None:
        if not rows:
            console.print(Text("No imports.", style="dim italic"))
            return
        drawn = cli_rich.table(
            "File",
            "Status",
            "Size",
            "Uploaded",
            "ID",
            title=title,
            whole=("File", "Status", "Size", "ID"),
            numbers=("Size",),
            lines=True,
        )
        for row in rows:
            word, colour, _ = _status(row)
            drawn.add_row(
                str(row["filename"]),
                cli_rich.tag(word, colour),
                format_bytes(row["size"]),
                cli_rich.when_text(console, row["created_at"]),
                Text(str(row["id"]), style="dim"),
            )
        console.print(drawn)

    return render


def render_export(console: Console, result: Mapping[str, Any]) -> None:
    """Where the zip went, and its size."""
    console.print(
        cli_rich.result_panel(
            console,
            "Exported",
            body=cli_rich.facts(
                {"File": str(result["path"]), "Size": format_bytes(result["size"])}
            ),
            title="content export",
        )
    )


def progress_line(row: Mapping[str, Any]) -> str:
    """The import as one line, for a bar or a log: status, percent and step."""
    word, _, _ = _status(row)
    parts = [word]
    if row.get("percent") is not None and row["status"] in ("running", "undoing"):
        parts.append(f"{row['percent']}%")
    if row.get("ahead"):
        parts.append(f"{row['ahead']} ahead")
    if row.get("message"):
        parts.append(str(row["message"]))
    return " - ".join(parts)

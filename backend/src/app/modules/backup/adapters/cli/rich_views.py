"""How the `backup` commands' lists and reports look on a terminal."""

from typing import TYPE_CHECKING, Any

from rich.console import Group
from rich.text import Text

from app.platform import cli_rich
from app.platform.cli_output import format_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from rich.console import Console, RenderableType

_LABEL_COLOURS = {
    "manual": "cyan",
    "scheduled": "green",
    "pre-migration": "yellow",
    "user-export": "magenta",
}

_FINDINGS = {
    "missing": "Missing",
    "checksum_mismatch": "Checksum differs",
    "unexpected": "Not expected",
    "manifest_invalid": "Manifest unreadable",
    "archive_digest_mismatch": "Archive checksum differs",
    "media_mismatch": "Media differs",
}


def render_backups(console: Console, rows: Sequence[Mapping[str, Any]]) -> None:
    """Archives, newest first: kind, size, age, version and database, and ID."""
    if not rows:
        console.print(Text("No backups yet.", style="dim italic"))
        return
    drawn = cli_rich.table(
        "Kind",
        "Size",
        "Created",
        "Version",
        "ID",
        title="Backups",
        whole=("Kind", "Created", "Version", "ID"),
        numbers=("Size",),
    )
    for row in rows:
        label = str(row["label"])
        drawn.add_row(
            cli_rich.tag(label, _LABEL_COLOURS.get(label, "white")),
            format_bytes(row["size"]),
            cli_rich.when_text(console, row["created_at"]),
            # The database revision under the version: what a restore would need.
            Text.assemble(
                (str(row["app_version"]), "green"),
                "\n",
                (str(row["alembic_revision"]), "dim"),
            ),
            Text(str(row["id"]), style="dim"),
        )
    console.print(drawn)
    total = sum(int(row["size"]) for row in rows)
    console.print(Text(f"{len(rows)} backups, {format_bytes(total)} in all", "dim"))


def render_verification(console: Console, result: Mapping[str, Any]) -> None:
    """Intact, or each problem found with what was expected and found."""
    findings: list[Mapping[str, Any]] = result["findings"]
    body: RenderableType | None = None
    if findings:
        drawn = cli_rich.table("Problem", "File", "Expected", "Found")
        for finding in findings:
            drawn.add_row(
                Text(_FINDINGS.get(finding["kind"], finding["kind"]), style="red"),
                finding["member"],
                Text(str(finding["expected"] or "-"), style="dim"),
                Text(str(finding["actual"] or "-"), style="dim"),
            )
        body = drawn
    else:
        body = cli_rich.facts({"ID": Text(str(result["id"]), style="dim")})
    console.print(
        cli_rich.result_panel(
            console,
            str(result["message"]),
            severity="fail" if findings else "ok",
            body=body,
            title="backup verify",
        )
    )


def _listed(console: Console, names: list[str], colour: str) -> Text:
    if not names:
        return cli_rich.none_text(console)
    return cli_rich.tags(names, colour, stacked=True)


def render_retention(console: Console, result: Mapping[str, Any]) -> None:
    """What retention removed and kept, and the space it freed."""
    dry_run = bool(result["dry_run"])
    removed = "Would delete" if dry_run else "Deleted"
    facts: dict[str, RenderableType | str] = {
        removed: _listed(console, result["deleted"], "red"),
        "Kept": _listed(console, result["kept"], "green"),
        "Space freed": format_bytes(result["freed_bytes"]),
    }
    for key, label in (
        ("orphans_removed", "Stray files removed"),
        ("user_exports_removed", "Old user exports removed"),
        ("unreadable", "Unreadable, left alone"),
    ):
        if result[key]:
            facts[label] = _listed(console, result[key], "yellow")
    console.print(
        cli_rich.result_panel(
            console,
            str(result["message"]),
            severity="info" if dry_run else "ok",
            body=Group(cli_rich.facts(facts)),
            title="backup prune",
        )
    )

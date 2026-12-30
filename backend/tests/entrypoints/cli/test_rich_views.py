"""Every list a command shows has its own terminal view, and those views draw."""

import ast
import io
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from app.modules.backup.adapters.cli import rich_views as backup_views
from app.modules.scheduling.adapters.cli import rich_views as job_views

pytestmark = pytest.mark.fast

SOURCE = Path(__file__).parents[3] / "src" / "app"

type Renderer = Callable[[Console, Any], None]


def _cli_modules() -> list[Path]:
    return [
        *SOURCE.glob("modules/*/adapters/cli/*.py"),
        *SOURCE.glob("entrypoints/cli/*.py"),
    ]


def test_every_list_a_command_shows_has_its_own_view() -> None:
    """A `Report` of rows (one with `empty=`) must say how it looks with `rich=`.

    Messages and fields read well in the generic panel; a bare table of every key
    does not, so a new list command has to get a view.
    """
    missing = []
    for path in _cli_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Report"
            ):
                continue
            keywords = {keyword.arg for keyword in node.keywords}
            if "empty" in keywords and "rich" not in keywords:
                missing.append(f"{path.relative_to(SOURCE)}:{node.lineno}")
    assert missing == []


def _draw(renderer: Renderer, value: object, *, ascii_only: bool = False) -> str:
    if ascii_only:
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
        renderer(Console(file=stream, width=110, color_system=None), value)
        stream.flush()
        return raw.getvalue().decode("ascii")
    out = io.StringIO()
    renderer(Console(file=out, width=110, highlight=False), value)
    return out.getvalue()


BACKUPS = [
    {
        "id": "01a2b3c4-0000-7000-8000-000000000001",
        "label": "pre-migration",
        "size": 3 * 1024 * 1024,
        "created_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        "alembic_revision": "d9b4e1a7c3f2",
        "app_version": "2027.01.0",
    },
    {
        "id": "01a2b3c4-0000-7000-8000-000000000002",
        "label": "scheduled",
        "size": 1024 * 1024,
        "created_at": "2020-01-01T00:00:00+00:00",
        "alembic_revision": "c4e8a2f6d0b3",
        "app_version": "2026.12.0",
    },
]


def test_backups_show_kind_size_age_and_a_total() -> None:
    """Sizes as on the web app, the age relative, and the space they take."""
    out = _draw(backup_views.render_backups, BACKUPS)
    assert "pre-migration" in out
    assert "3.0 MiB" in out
    assert "about 2 hours ago" in out
    assert "01a2b3c4-0000-7000-8000-000000000001" in out
    assert "2 backups, 4.0 MiB in all" in out
    assert "No backups yet." in _draw(backup_views.render_backups, [])
    assert "pre-migration" in _draw(
        backup_views.render_backups, BACKUPS, ascii_only=True
    )


def test_verification_lists_each_problem() -> None:
    """Intact in a green panel; problems in a table, worded."""
    intact = {"message": "Backup is intact", "id": "b", "findings": []}
    assert "Backup is intact" in _draw(backup_views.render_verification, intact)
    broken = {
        "message": "Backup has problems",
        "id": "b",
        "findings": [
            {
                "kind": "checksum_mismatch",
                "member": "db.dump",
                "expected": "aa",
                "actual": "bb",
            },
            {
                "kind": "missing",
                "member": "media/x.jpg",
                "expected": None,
                "actual": None,
            },
        ],
    }
    out = _draw(backup_views.render_verification, broken)
    assert "Checksum differs" in out
    assert "media/x.jpg" in out
    assert "Missing" in out
    assert "Checksum differs" in _draw(
        backup_views.render_verification, broken, ascii_only=True
    )


def _prune(dry_run: bool, **extra: list[str]) -> dict[str, object]:
    report: dict[str, object] = {
        "message": "Dry run: nothing was deleted" if dry_run else "Retention applied",
        "dry_run": dry_run,
        "deleted": ["old-1"],
        "kept": ["new-1", "new-2"],
        "freed_bytes": 2048,
        "orphans_removed": [],
        "unreadable": [],
        "user_exports_removed": [],
        "tag": "",
    }
    return report | extra


def test_retention_says_what_went_and_what_stayed() -> None:
    """Deleted or would be, kept, space freed, and extras only when there are any."""
    out = _draw(backup_views.render_retention, _prune(dry_run=False))
    assert "Deleted" in out
    assert "new-2" in out
    assert "2.0 KiB" in out
    assert "Stray files" not in out
    dry = _draw(backup_views.render_retention, _prune(dry_run=True, unreadable=["bad"]))
    assert "Would delete" in dry
    assert "Unreadable, left alone" in dry


def test_jobs_show_lane_schedule_next_run_and_running() -> None:
    """A job by hand reads "Not scheduled"; a running one is marked."""
    rows = [
        {
            "job_key": "backup.create",
            "lane": "heavy",
            "schedule": "0 3 * * *",
            "next_run_at": datetime(2027, 1, 2, 3, 0, tzinfo=UTC),
            "active_run_id": "r",
        },
        {
            "job_key": "media.cleanup",
            "lane": "default",
            "schedule": None,
            "next_run_at": None,
            "active_run_id": None,
        },
    ]
    out = _draw(job_views.render_jobs, rows)
    assert "backup.create" in out
    assert "heavy" in out
    assert "0 3 * * *" in out
    assert "2027-01-0" in out
    assert "running" in out
    assert "Not scheduled" in out
    assert "No jobs are registered." in _draw(job_views.render_jobs, [])
    assert "running" in _draw(job_views.render_jobs, rows, ascii_only=True)


def test_a_job_run_is_marked_by_how_it_ended() -> None:
    """A failure shows its error."""
    ok = {"run_id": "r", "job_key": "media.cleanup", "status": "succeeded"}
    assert "Run succeeded" in _draw(job_views.render_run, ok)
    failed = ok | {"status": "failed", "error": "disk full"}
    out = _draw(job_views.render_run, failed)
    assert "Run failed" in out
    assert "disk full" in out

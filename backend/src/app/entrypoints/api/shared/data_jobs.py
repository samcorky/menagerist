"""Scheduled retention of deleted content, composed across modules."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.entrypoints.api.shared.purge_deleted import (
    PurgeDeletedContentCommand,
    PurgeDeletedContentResult,
    build_purge_deleted_content,
)
from app.platform.config.retention import get_retention_settings
from app.platform.units import duration_of
from app.shared_kernel.jobs import JobContribution, JobDefinition, JobResult, job
from app.shared_kernel.progress import NULL_PROGRESS

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor
    from app.shared_kernel.progress import ProgressReporter


@job(
    JobDefinition(
        job_key="data.purge_deleted",
        schedule_key="retention.purge_schedule",
        stale_after_intervals=3,
        # A permanent deletion runs only on a schedule an administrator has set; by
        # hand it can only be a dry run, which counts and changes nothing.
        run_now_requires={"dry_run": True},
        inputs={
            "type": "object",
            "properties": {
                "dry_run": {
                    "type": "boolean",
                    "title": "Dry run",
                    "description": "Count what would be removed and change nothing.",
                    "default": False,
                },
                "older_than_days": {
                    "type": "number",
                    "multipleOf": 1,
                    "title": "Older than (days)",
                    "description": (
                        "Count what was deleted more than this many days ago. "
                        + "0 uses the retention period."
                    ),
                    "minimum": 0,
                    "default": 0,
                },
            },
        },
        title="Permanently remove old deleted items",
        description=(
            "Permanently removes items, connections and collections that have been "
            + "in Recently deleted for longer than the retention period, and the "
            + "item types, connection types and presets removed with an example "
            + "pack, unless something still uses them."
        ),
    )
)
async def purge_deleted_content(
    actor: Actor,
    progress: ProgressReporter = NULL_PROGRESS,
    arguments: dict[str, Any] | None = None,
) -> JobResult:
    """Hard-delete everything deleted before the cutoff, or count it in a dry run.

    The cutoff is the retention period unless the run asks for another age.
    """
    arguments = arguments or {}
    dry_run = bool(arguments.get("dry_run", False))
    days = int(arguments.get("older_than_days") or 0)
    days = days or duration_of(get_retention_settings().deleted_ttl).days
    cutoff = datetime.now(UTC) - timedelta(days=days)
    result = await build_purge_deleted_content().handle(
        PurgeDeletedContentCommand(older_than=cutoff, dry_run=dry_run), actor
    )
    return purge_summary(result, dry_run=dry_run, days=days)


_KINDS = (
    ("items", "item", "items"),
    ("connections", "connection", "connections"),
    ("collections", "collection", "collections"),
    ("views", "view", "views"),
    ("item_types", "item type", "item types"),
    ("relationship_types", "connection type", "connection types"),
    ("presets", "preset", "presets"),
)


def purge_summary(
    result: PurgeDeletedContentResult, *, dry_run: bool, days: int
) -> JobResult:
    """Word what a purge removed, or for a dry run would remove."""
    counts = {key: getattr(result, key) for key, _, _ in _KINDS}
    parts = [
        f"{counts[key]} {one if counts[key] == 1 else many}"
        for key, one, many in _KINDS
        if counts[key]
    ]
    what = ", ".join(parts[:-1])
    what = f"{what} and {parts[-1]}" if what else "".join(parts)
    verb = "Would remove" if dry_run else "Removed"
    older = f"deleted more than {days} days ago"
    message = f"{verb} {what}, {older}." if parts else f"Nothing {older} to remove."
    return JobResult(message=message, counts=counts)


def data_schedules() -> dict[str, str]:
    """Expose the deployment schedule to the settings-backed schedule source."""
    return {"retention.purge_schedule": get_retention_settings().purge_schedule}


def data_job_contribution() -> JobContribution:
    """The cross-module retention job and its deployment schedule."""
    return JobContribution.from_handlers(
        purge_deleted_content, schedules=data_schedules
    )

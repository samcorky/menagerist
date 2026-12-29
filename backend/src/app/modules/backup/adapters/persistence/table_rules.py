"""Explicit policies for every table in a reflected instance schema."""

from enum import StrEnum

from app.modules.backup.domain.errors import CorruptBackupError


class TableRule(StrEnum):
    """Treatment of a table during instance backup and restore."""

    KEEP = "keep"
    SKIP = "skip"
    IGNORE = "ignore"


TABLE_RULES = {
    **dict.fromkeys(
        (
            "users",
            "nodes",
            "node_favourites",
            "edges",
            "history_entries",
            "collections",
            "collection_members",
            "collection_favourites",
            "saved_views",
            "saved_mappings",
            "media_assets",
            "media_attachments",
            "node_types",
            "edge_types",
            "presets",
            "example_installations",
            "source_links",
            "enrichment_links",
            "enrichment_rejected_matches",
            "enrichment_type_sources",
            "setting_values",
            "memory_entries",
            "areas",
        ),
        TableRule.KEEP,
    ),
    # Derived from the items, and made again after a restore.
    "node_points": TableRule.SKIP,
    "edge_points": TableRule.SKIP,
    "api_tokens": TableRule.SKIP,
    "devices": TableRule.SKIP,
    "sessions": TableRule.SKIP,
    "sign_in_attempts": TableRule.SKIP,
    "job_runs": TableRule.SKIP,
    # Uploads waiting to import: their files are not in a backup either.
    "item_imports": TableRule.SKIP,
    # Queued enrichment work: the links it made are kept with the content.
    "enrichment_runs": TableRule.SKIP,
    # What a scan found: another scan finds it again.
    "enrichment_findings": TableRule.SKIP,
    "schedule_cursors": TableRule.SKIP,
    # Cached replies and counters: rebuilt on use, and unlogged.
    "short_lived_entries": TableRule.SKIP,
    "update_checks": TableRule.SKIP,
    # Each process's counts since it started; meaningless in another instance.
    "process_metrics": TableRule.SKIP,
    "worker_heartbeats": TableRule.SKIP,
    "alembic_version": TableRule.IGNORE,
}


def table_rule(name: str) -> TableRule:
    """Return an explicit policy, refusing unclassified schema additions."""
    if name not in TABLE_RULES:
        raise CorruptBackupError(f"No backup rule for table {name!r}")
    return TABLE_RULES[name]

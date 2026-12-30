import asyncio
import json
import logging
import platform
import sys
from contextlib import nullcontext
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import structlog
from cyclopts import App, Parameter
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.cli.data import data_app
from app.modules.backup.adapters.cli.backup_app import (
    backup_app,
    use_access_guard as use_backup_access_guard,
    use_operations,
    use_settings_reader as use_backup_settings_reader,
    use_user_operations,
)
from app.modules.identity.adapters.cli.identity_app import (
    identity_app,
    use_access_guard,
    use_existing_data_claim,
)
from app.modules.identity.adapters.cli.session_app import session_app
from app.modules.identity.adapters.cli.token_app import token_app
from app.modules.media.adapters.cli.media_app import media_app
from app.modules.scheduling.adapters.cli.job_app import (
    job_app,
    use_operations as use_job_operations,
)
from app.platform.app_info import load_app_info
from app.platform.cli_output import (
    RESULT_ACTION,
    SHELL_RESULT_ACTION,
    OutputFormat,
    Report,
    resolved_format,
    set_format,
)
from app.platform.cli_progress import activity, confirm
from app.platform.logging_config import CurrentStderr, configure_logging

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.backup.domain.backup import BackupSummary
    from app.modules.identity.ports.existing_data_claim import ExistingDataClaim
    from app.modules.scheduling.application.list_jobs import JobStatus
    from app.modules.scheduling.domain.job_run import JobRun
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.progress import ProgressReporter
    from app.shared_kernel.settings import SettingsReader

configure_logging()
app_info = load_app_info()
logger = structlog.get_logger(__name__)

BACKEND_SRC_PATH = Path(__file__).resolve().parents[3]

app = App(
    name=app_info.name,
    version=app_info.version,
    result_action=RESULT_ACTION,
)


app.meta.result_action = RESULT_ACTION


def _runs_until_stopped(tokens: tuple[str, ...]) -> bool:
    remaining = iter(tokens)
    for token in remaining:
        if token == "--format":
            next(remaining, None)  # its value is not the command
        elif not token.startswith("-"):
            return token in {"serve", "worker"}
    return False


@app.meta.default
def main(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    verbose: Annotated[bool, Parameter(name=["--verbose", "-v"])] = False,
    quiet: Annotated[bool, Parameter(name=["--quiet", "-q"])] = False,
    output_format: Annotated[
        OutputFormat, Parameter(name="--format")
    ] = OutputFormat.AUTO,
    json_output: Annotated[bool, Parameter(name="--json", negative="")] = False,
) -> object:
    """Menagerist CLI.

    Args:
        tokens: Remaining command-line tokens, forwarded to the command apps.
        verbose: Log at DEBUG level, overriding `LOG_LEVEL`.
        quiet: Log only errors.
        output_format: How results are shown: `rich` (panels and tables, the default
            on a terminal), `plain` (lines, the default when piped) or `json`.
        json_output: Show results as JSON; the same as `--format json`.
    """
    if verbose and quiet:
        raise SystemExit("--verbose and --quiet cannot be used together.")
    if json_output and output_format not in (OutputFormat.AUTO, OutputFormat.JSON):
        raise SystemExit("--json cannot be combined with --format other than json.")
    set_format(OutputFormat.JSON if json_output else output_format)
    # Results own stdout. Only the commands a container runs keep logging there.
    # Stderr is looked up at each write so a live bar can print log lines above itself.
    stream = sys.stdout if _runs_until_stopped(tokens) else CurrentStderr()
    level = logging.DEBUG if verbose else logging.ERROR if quiet else None
    configure_logging(level=level, stream=stream)
    return app(tokens)


migrate_app = App(name="migrate", help="Manage database migrations.")
app.command(migrate_app)

# The operations below are wired by name but imported when a command runs: they pull
# in the backup, scheduling and database code, which `serve` and `worker-health`
# (run every 30 s by the worker's health check) do not need to start.


async def _list_jobs() -> list[JobStatus]:
    from app.entrypoints.cli.scheduling import list_jobs_cli

    return await list_jobs_cli()


async def _run_job(job_key: str) -> JobRun:
    from app.entrypoints.cli.scheduling import run_job_cli

    return await run_job_cli(job_key)


def _settings_reader() -> SettingsReader:
    from app.entrypoints.api.shared.settings_reader import get_settings_reader

    return get_settings_reader()


async def _create_backup(label: str, progress: ProgressReporter) -> BackupSummary:
    from app.entrypoints.api.shared.backup_operations import create_backup

    return await create_backup(label=label, progress=progress)


async def _restore_backup(
    backup_id: UUID, replace: bool, guard: AccessGuard, progress: ProgressReporter
) -> None:
    from app.entrypoints.cli.backups import restore_backup

    await restore_backup(backup_id, replace=replace, guard=guard, progress=progress)


async def _export_user(
    user_id: UUID, output: Path, progress: ProgressReporter
) -> BackupSummary:
    from app.entrypoints.cli.backups import export_user_data

    return await export_user_data(user_id, output, progress)


async def _import_user(
    user_id: UUID, archive: Path, progress: ProgressReporter
) -> None:
    from app.entrypoints.cli.backups import import_user_data

    await import_user_data(user_id, archive, progress)


app.command(media_app)
app.command(data_app)
use_job_operations(_list_jobs, _run_job)
app.command(job_app)
use_backup_access_guard(get_access_guard())
use_backup_settings_reader(_settings_reader)
use_operations(_create_backup, _restore_backup)
use_user_operations(_export_user, _import_user)
app.command(backup_app)


@app.command
def worker(*, identity_file: Path | None = None) -> None:
    """Run recurring and queued jobs until the process receives a stop signal.

    Args:
        identity_file: Process identity shared with worker-health; defaults to /tmp
            in the container. Use a separate path for each local worker.
    """
    from app.entrypoints.cli.scheduling import run_worker_cli

    if identity_file is None:
        asyncio.run(run_worker_cli())
    else:
        asyncio.run(run_worker_cli(identity_file=identity_file))


@app.command(name="status")
def status() -> Report:
    """Run the checks the Status page shows: exit 0 ready, 1 warning, 2 failure."""
    from app.entrypoints.cli.system import status as run_status

    return run_status()


@app.command(name="metrics")
def metrics(*, output_file: Path | None = None) -> Report:
    """Show what a Prometheus scrape would read: tables on a terminal, else the text.

    Args:
        output_file: Write the Prometheus text to this file, replacing it in one step
            (for node_exporter's textfile collector).
    """
    from app.entrypoints.cli.system import metrics as run_metrics

    return run_metrics(output_file=output_file)


@app.command(name="worker-health")
def worker_health(*, identity_file: Path | None = None) -> Report:
    """Check this worker process's heartbeat; exit with one when unhealthy.

    Args:
        identity_file: The identity file used by the worker being checked.
    """
    from app.entrypoints.cli.scheduling import (
        check_worker_health_cli,
        default_worker_identity_file,
    )

    # Docker stores probe output; asyncio.run logs its event loop at DEBUG.
    logging.getLogger("asyncio").setLevel(logging.INFO)
    if asyncio.run(check_worker_health_cli(identity_file=identity_file)):
        return Report(
            value={"message": "Worker is healthy.", "healthy": True},
            title="Worker health",
        )
    if (identity_file or default_worker_identity_file()).exists():
        message = "Worker is unhealthy: no recent heartbeat for this process."
    else:
        message = " ".join(
            (
                "Worker is unhealthy: no worker has started in this container.",
                "Run this in the worker container; the API is checked over HTTP.",
            )
        )
    return Report(
        value={"message": message, "healthy": False},
        title="Worker health",
        exit_code=1,
    )


def _claim_existing_data(session: AsyncSession) -> ExistingDataClaim:
    """Build the claim identity cannot build itself: it spans the other modules."""
    from app.entrypoints.api.shared.bridges.claim_existing_data import (
        build_sql_claim_existing_data,
    )

    return build_sql_claim_existing_data(session)


use_existing_data_claim(_claim_existing_data)
use_access_guard(get_access_guard())
identity_app.command(session_app)
identity_app.command(token_app)
app.command(identity_app)

schema_app = App(name="schema", help="Inspect the API schema.")
# The dumped schema carries this instead of the build's version (see `dump`).
_SCHEMA_DUMP_VERSION = "0.0.0"


def _without_build_details(schema: dict[str, Any]) -> dict[str, Any]:
    """Return the schema without the parts of `info` that depend on the build."""
    info = {**schema["info"], "version": _SCHEMA_DUMP_VERSION}
    if "license" in info:
        info["license"] = {k: v for k, v in info["license"].items() if k != "url"}
    return {**schema, "info": info}


app.command(schema_app)

settings_app = App(
    name="settings",
    help="List and change the settings an administrator can change in the app.",
)
app.command(settings_app)


@settings_app.command(name="list")
def settings_list(*, section: str | None = None) -> Report:
    """List the settings, and where each value is from.

    Args:
        section: Only the settings whose section title contains this text.
    """
    from app.entrypoints.cli.settings import list_settings

    return list_settings(section=section)


@settings_app.command(name="get")
def settings_get(key: str) -> Report:
    """Show one setting: its value, default and where the value is from.

    Args:
        key: The setting's key, as `settings list` shows it.
    """
    from app.entrypoints.cli.settings import get_setting

    return get_setting(key)


@settings_app.command(name="set")
def settings_set(key: str, value: str) -> Report:
    """Change a setting, checked as the Settings page checks it.

    Args:
        key: The setting's key, as `settings list` shows it.
        value: JSON where it parses (`true`, `30`, `["a", "b"]`), otherwise text.
    """
    from app.entrypoints.cli.settings import set_setting

    return set_setting(key, value)


@settings_app.command(name="reset")
def settings_reset(key: str) -> Report:
    """Go back to the default, or to the deployment's value where it sets one.

    Args:
        key: The setting's key, as `settings list` shows it.
    """
    from app.entrypoints.cli.settings import reset_setting

    return reset_setting(key)


content_app = App(
    name="content",
    help="Import and export an account's items, as its Import page and export do.",
)
app.command(content_app)
# Loaded only when run: the transfer use cases are heavy for every other command.
_CONTENT = "app.entrypoints.cli.content"
content_app.command(f"{_CONTENT}:import_file", name="import")
content_app.command(f"{_CONTENT}:imports", name="imports")
content_app.command(f"{_CONTENT}:undo", name="undo")
content_app.command(f"{_CONTENT}:export", name="export")


def _banner() -> Panel:
    """A panel naming the build, so a pasted screenshot says what was running."""
    build = app_info.build
    facts = Table.grid(padding=(0, 2))
    facts.add_column(style="dim")
    facts.add_column()
    revision = build.short_sha or "unknown"
    if build.dirty:
        revision += " (uncommitted changes)"
    facts.add_row("Revision", revision)
    if build.branch:
        facts.add_row("Branch", build.branch)
    if build.build_timestamp:
        facts.add_row("Built", build.build_timestamp.strftime("%Y-%m-%d %H:%M %Z"))
    facts.add_row("Python", platform.python_version())
    title = Text.assemble((app_info.name, "bold"), f" {app_info.version}")
    return Panel(
        Group(facts, Text("\nType `help` for commands, `version` for details.", "dim")),
        title=title,
        title_align="left",
        border_style="cyan",
        expand=False,
    )


@app.default
def shell() -> None:
    """Start the interactive shell."""
    # Only a terminal gets the greeting; JSON and text output must stay clean.
    if resolved_format() is OutputFormat.RICH:
        Console().print(_banner())
    app.interactive_shell(
        prompt=f"{app_info.name}> ", intro="", result_action=SHELL_RESULT_ACTION
    )


@app.command(name="format")
def set_output_format(output_format: OutputFormat) -> dict[str, object]:
    """Change how results are shown for the rest of this shell session.

    Args:
        output_format: `auto`, `rich`, `text` or `json`.
    """
    set_format(output_format)
    return {"message": f"Results are now shown as {output_format.value}."}


@app.command
def version() -> Report:
    """Show the version and the build this is running."""
    return Report(value=app_info.details(), title=f"{app_info.name} build")


@app.command
def help() -> None:
    """Display the help screen."""
    app.help_print()


class ServeLogLevel(StrEnum):
    """Mirrors `granian.log.LogLevels` without requiring granian to be imported.

    Granian is a heavy import (pulls in its Rust extension and server modules),
    so it is only imported inside `serve()`, when actually needed. This enum lets
    cyclopts validate and display `--log-level` choices without paying that cost
    for every other CLI command.
    """

    critical = "critical"
    error = "error"
    warning = "warning"
    warn = "warn"
    info = "info"
    debug = "debug"
    notset = "notset"


def _check_workers(_type: type, value: int | str) -> None:
    """Cyclopts validator: `auto`, or a worker count inside the supported range."""
    from app.platform.connection_budget import validate_workers

    if value is not None and value != "auto":
        validate_workers(int(value))


def _warn_if_connections_exceed_limit(workers: int) -> None:
    """Log a warning when the pools could outgrow Postgres' `max_connections`."""
    from app.platform import connection_budget

    limit = asyncio.run(connection_budget.fetch_max_connections())
    if limit is None:
        return
    if message := connection_budget.connection_warning(
        workers=workers, max_connections=limit
    ):
        logger.warning(message)


@app.command
def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    workers: Annotated[
        int | Literal["auto"] | None, Parameter(validator=_check_workers)
    ] = None,
    reload: bool = False,
    access_log: bool = False,
    log_level: ServeLogLevel = ServeLogLevel.info,
    migrate: bool = False,
    backup: bool = True,
) -> None:
    """Run the API server.

    Args:
        host: Address to bind the server to.
        port: Port to bind the server to.
        workers: Number of worker processes, 1 to 16, or `auto` for one per CPU
            core on a host and one in a container or when reloading. Defaults to
            the `server.workers` setting (`MENAGERIST_SERVER_WORKERS`, `auto`).
        reload: Restart workers when application code changes.
        access_log: Also write Granian's own access line. Off by default because
            the API logs one access line per request itself (with the user and
            session ids); `MENAGERIST_LOG_ACCESS=false` turns that one off.
        log_level: Minimum level for Granian's own server logs.
        backup: Honour the configured pre-migration backup policy.
        migrate: Apply pending database migrations before starting. Safe with
            several instances: one takes a database lock and migrates, the
            others wait and find nothing to do.
    """
    from granian import Granian
    from granian.constants import Interfaces, Loops
    from granian.log import LogLevels

    from app.platform.logging_config import (
        GRANIAN_ACCESS_LOG_FORMAT,
        granian_log_dictconfig,
    )

    if migrate:
        upgrade(backup=backup)
    from app.platform import worker_count
    from app.platform.config import get_server_settings

    server_settings = get_server_settings()
    requested = server_settings.workers if workers is None else workers
    container = worker_count.in_container(
        server_settings.in_container,
        kubernetes_host=server_settings.kubernetes_service_host,
    )
    cpus = worker_count.available_cpus()
    workers = worker_count.resolve_workers(
        requested, container=reload or container, cpus=cpus
    )
    logger.info(
        "web server workers",
        workers=workers,
        reason=worker_count.explain_workers(
            requested, reload=reload, container=container, workers=workers
        ),
    )
    _warn_if_connections_exceed_limit(workers)

    server = Granian(
        target="app.entrypoints.api.application:app",
        address=host,
        port=port,
        interface=Interfaces.ASGI,
        workers=workers,
        reload=reload,
        reload_paths=[BACKEND_SRC_PATH],
        loop=Loops.auto,
        log_level=LogLevels(log_level.value),
        log_dictconfig=granian_log_dictconfig(),
        log_access=access_log,
        log_access_format=GRANIAN_ACCESS_LOG_FORMAT,
    )
    server.serve()


def _enable_migration_logs() -> bool:
    """Show alembic's step lines unless `-q` asked for quiet; say whether they show."""
    if logging.getLogger().getEffectiveLevel() > logging.INFO:
        return False
    logging.getLogger("alembic.runtime.migration").setLevel(logging.INFO)
    return True


@migrate_app.command
def upgrade(revision: str = "head", *, backup: bool = True) -> dict[str, object]:
    """Upgrade the database to `revision`.

    Args:
        revision: Target revision, or "head" for the latest.
        backup: Honour the configured pre-migration backup policy.
    """
    steps_shown = _enable_migration_logs()
    logger.debug("starting database upgrade", revision=revision)
    from app.entrypoints.cli.backups import upgrade_with_backup

    # With the step lines hidden, a spinner shows that something is happening.
    with nullcontext() if steps_shown else activity("Upgrading the database"):
        upgrade_with_backup(revision, backup=backup)
    logger.info("database upgrade complete", revision=revision)
    return {"message": "Database upgraded", "revision": revision, "backup": backup}


@migrate_app.command
def downgrade(
    revision: str, *, yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False
) -> dict[str, object]:
    """Downgrade the database to `revision`.

    Args:
        revision: Target revision.
        yes: Do not ask for confirmation.
    """
    from app.platform import alembic_runner

    confirm(f"Downgrade the database to {revision}? Data may be lost.", assume_yes=yes)
    _enable_migration_logs()
    logger.debug("starting database downgrade", revision=revision)
    alembic_runner.downgrade(revision)
    logger.info("database downgrade complete", revision=revision)
    return {"message": "Database downgraded", "revision": revision}


@migrate_app.command
def revision(message: str, *, autogenerate: bool = True) -> dict[str, object]:
    """Create a new migration script.

    Args:
        message: Short description of the migration.
        autogenerate: Diff current models against the database schema.
    """
    from app.platform import alembic_runner

    logger.debug(
        "starting migration revision", message=message, autogenerate=autogenerate
    )
    alembic_runner.make_revision(message, autogenerate=autogenerate)
    logger.info("migration revision complete", message=message)
    return {
        "message": "Migration created",
        "description": message,
        "autogenerate": autogenerate,
    }


@schema_app.command
def dump(
    *,
    output: Path = Path("openapi.json"),
    check: bool = False,
    with_version: bool = False,
) -> dict[str, object]:
    """Write the API's OpenAPI schema to a file.

    The committed contract pins `info.version` and leaves out `info.license.url`: the
    version and the commit-specific licence link both change with every commit and
    would make the file permanently stale.

    Args:
        output: Path to write the schema JSON to.
        check: Write nothing and exit with an error if the file is out of date.
        with_version: Keep the build's real `info.version` and licence link, for a
            schema to publish or attach to a release. It cannot be checked against
            the committed file.
    """
    if check and with_version:
        msg = "--check compares against the pinned version; drop --with-version."
        raise SystemExit(msg)
    from app.entrypoints.api import create_app

    schema = create_app().openapi()
    if not with_version:
        schema = _without_build_details(schema)
    text = json.dumps(schema, indent=2) + "\n"
    if check:
        if not output.is_file() or output.read_text(encoding="utf-8") != text:
            msg = f"Out of date: {output}. Run `poe dump-schema`."
            raise SystemExit(msg)
        return {"message": "OpenAPI schema is up to date", "output": output}
    logger.debug("dumping API schema", output=str(output))
    output.write_text(text, encoding="utf-8", newline="\n")
    logger.info("schema dump complete", output=str(output))
    return {
        "message": "OpenAPI schema written",
        "output": output,
        "size": output.stat().st_size,
    }


@settings_app.command(name="docs")
def settings_docs(*, root: Path, check: bool = False) -> dict[str, object]:
    """Write `.env.example` and `docs/settings.md` from the settings and Compose files.

    Args:
        root: Repository root to write under; there is no default, so nothing is
            written to the wrong place.
        check: Write nothing and exit with an error if either file is out of date.
    """
    from app.platform.config import ALL_SETTINGS
    from app.platform.config._compose import read_compose_files
    from app.platform.config._reference import reference_files

    files = reference_files(ALL_SETTINGS, read_compose_files(root))
    stale = [
        name
        for name, text in files.items()
        if not (root / name).is_file()
        or (root / name).read_text(encoding="utf-8") != text
    ]
    if check:
        if stale:
            msg = f"Out of date: {', '.join(stale)}. Run `poe generate-settings-docs`."
            raise SystemExit(msg)
        return {"message": "Settings reference is up to date", "files": list(files)}
    for name in stale:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(files[name], encoding="utf-8", newline="\n")
    return {"message": "Settings reference written", "updated": stale}


if __name__ == "__main__":
    app.meta()

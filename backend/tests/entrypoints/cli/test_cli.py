import inspect
import json
import logging
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator


import pytest
from cyclopts import App

from app.entrypoints import cli
from app.entrypoints.cli import ServeLogLevel
from app.platform.app_info import AppInfo
from app.platform.build_info import BuildInfo
from app.platform.cli_output import (
    RESULT_ACTION,
    SHELL_RESULT_ACTION,
    OutputFormat,
    Report,
    resolved_format,
    set_format,
)
from app.platform.logging_config import CurrentStderr


def test_main_forwards_tokens_to_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    """The meta command hands unconsumed tokens off to the real app unchanged."""
    calls = []
    monkeypatch.setattr(cli, "app", lambda tokens: calls.append(tokens))

    cli.main("schema", "dump", verbose=False)

    assert calls == [("schema", "dump")]


def test_main_without_a_level_flag_leaves_the_log_level_to_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without `-v` or `-q`, `LOG_LEVEL` decides; only the stream is chosen."""
    configure_logging_calls = []
    monkeypatch.setattr(
        cli,
        "configure_logging",
        lambda **kwargs: configure_logging_calls.append(kwargs),
    )
    monkeypatch.setattr(cli, "app", lambda tokens: None)

    cli.main(verbose=False)

    [call] = configure_logging_calls
    assert call["level"] is None
    assert isinstance(call["stream"], CurrentStderr)


def test_main_with_verbose_forces_debug_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """`-v` reconfigures logging at DEBUG, overriding whatever `LOG_LEVEL` set."""
    configure_logging_calls = []
    monkeypatch.setattr(
        cli,
        "configure_logging",
        lambda **kwargs: configure_logging_calls.append(kwargs),
    )
    monkeypatch.setattr(cli, "app", lambda tokens: None)

    cli.main(verbose=True)

    [call] = configure_logging_calls
    assert call["level"] == logging.DEBUG
    assert isinstance(call["stream"], CurrentStderr)


def test_main_with_quiet_shows_only_errors_on_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`-q` keeps stdout for a command's own output: errors only, and on stderr."""
    configure_logging_calls = []
    monkeypatch.setattr(
        cli,
        "configure_logging",
        lambda **kwargs: configure_logging_calls.append(kwargs),
    )
    monkeypatch.setattr(cli, "app", lambda tokens: None)

    cli.main(quiet=True)

    [call] = configure_logging_calls
    assert call["level"] == logging.ERROR
    assert isinstance(call["stream"], CurrentStderr)


@pytest.mark.parametrize(
    ("tokens", "stream"),
    [
        (("worker",), "stdout"),
        (("--format", "json", "worker"), "stdout"),
        (("-v", "--format", "json", "backup", "list"), "stderr"),
        (("serve", "--port", "1"), "stdout"),
        (("backup", "list"), "stderr"),
        ((), "stderr"),
    ],
)
def test_logs_go_to_stderr_except_for_the_commands_a_container_runs(
    monkeypatch: pytest.MonkeyPatch, tokens: tuple[str, ...], stream: str
) -> None:
    """Results own stdout; `serve` and `worker` keep logging there for containers."""
    calls = []
    monkeypatch.setattr(cli, "configure_logging", lambda **kw: calls.append(kw))
    monkeypatch.setattr(cli, "app", lambda _tokens: None)

    cli.main(*tokens)

    chosen = calls[0]["stream"]
    if stream == "stdout":
        assert chosen is sys.stdout
    else:
        assert isinstance(chosen, CurrentStderr)


def test_main_refuses_verbose_and_quiet_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two flags contradict each other, so the CLI says so rather than picking."""
    monkeypatch.setattr(cli, "app", lambda tokens: pytest.fail("must not run"))

    with pytest.raises(SystemExit, match="cannot be used together"):
        cli.main(verbose=True, quiet=True)


def test_shell_starts_the_interactive_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default command starts cyclopts' interactive shell with the app's name."""
    calls = []
    monkeypatch.setattr(
        App, "interactive_shell", lambda self, **kwargs: calls.append(kwargs)
    )

    cli.shell()

    assert calls == [
        {
            "prompt": f"{cli.app_info.name}> ",
            "intro": "",
            "result_action": SHELL_RESULT_ACTION,
        }
    ]


def test_shell_greets_with_the_build(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The shell opens with a panel naming the version and revision."""
    monkeypatch.setattr(App, "interactive_shell", lambda self, **kwargs: None)
    set_format(OutputFormat.RICH)
    build = BuildInfo(short_sha="abc1234", branch="main", dirty=True)
    monkeypatch.setattr(
        cli, "app_info", AppInfo(project=cli.app_info.project, build=build)
    )

    cli.shell()

    out = capsys.readouterr().out
    assert cli.app_info.version in out
    assert "abc1234 (uncommitted changes)" in out
    assert "main" in out


@pytest.mark.parametrize("output_format", [OutputFormat.JSON, OutputFormat.TEXT])
def test_shell_stays_quiet_when_results_are_not_for_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: OutputFormat,
) -> None:
    """A banner ahead of JSON or text would break whatever reads stdout."""
    monkeypatch.setattr(App, "interactive_shell", lambda self, **kwargs: None)
    set_format(output_format)

    cli.shell()

    assert capsys.readouterr().out == ""


def test_a_failing_command_does_not_end_the_shell(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`worker-health` exits 1 when unhealthy; typed in the shell it only reports."""
    shell_app = App(result_action=RESULT_ACTION)

    @shell_app.command
    def unhealthy() -> Report:
        return Report(value={"message": "Not well."}, exit_code=1)

    @shell_app.command
    def healthy() -> dict[str, object]:
        return {"message": "Fine."}

    lines = iter(["unhealthy", "healthy"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(lines))

    with pytest.raises(StopIteration):  # input runs dry only if the shell carried on
        shell_app.interactive_shell(intro="", result_action=SHELL_RESULT_ACTION)

    out = capsys.readouterr().out
    assert "Not well." in out
    assert "Fine." in out


def test_format_command_changes_how_later_results_are_shown() -> None:
    """Inside the shell `format json` switches the process-wide output format."""
    result = cli.set_output_format(OutputFormat.JSON)

    assert resolved_format() is OutputFormat.JSON
    assert result == {"message": "Results are now shown as json."}


def test_version_reports_the_build_details() -> None:
    """`version` returns the build facts for the root app to show."""
    report = cli.version()

    assert report.value == cli.app_info.details()
    assert report.value["version"] == cli.app_info.version


def test_help_prints_the_help_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """The `help` command delegates to cyclopts' own help printer."""
    calls = []
    monkeypatch.setattr(App, "help_print", lambda self: calls.append(True))

    cli.help()

    assert calls == [True]


def test_serve_configures_granian_from_the_given_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`serve` wires host/port/workers/etc. into Granian and starts serving."""
    from granian.log import LogLevels

    granian_calls: list[dict[str, object] | str] = []

    class FakeGranian:
        def __init__(self, **kwargs: object) -> None:
            granian_calls.append(kwargs)

        def serve(self) -> None:
            granian_calls.append("served")

    monkeypatch.setattr("granian.Granian", FakeGranian)

    cli.serve(
        host="0.0.0.0",
        port=9000,
        workers=2,
        reload=True,
        access_log=False,
        log_level=ServeLogLevel.debug,
    )

    assert len(granian_calls) == 2
    kwargs = granian_calls[0]
    assert isinstance(kwargs, dict)
    assert kwargs["address"] == "0.0.0.0"
    assert kwargs["port"] == 9000
    assert kwargs["workers"] == 2
    assert kwargs["reload"] is True
    assert kwargs["log_access"] is False
    assert kwargs["log_level"] == LogLevels.debug
    assert granian_calls[1] == "served"


def test_serve_prepares_the_metrics_directory_before_the_workers_and_removes_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The directory exists when Granian starts, and is cleaned up when it stops."""
    from app.platform.config import api

    order: list[str] = []
    made = tmp_path / "metrics"

    class FakeGranian:
        def __init__(self, **kwargs: object) -> None:
            order.append("configured")

        def serve(self) -> None:
            order.append("served")

    monkeypatch.setattr("granian.Granian", FakeGranian)

    def prepare() -> Path:
        order.append("prepared")
        return made

    monkeypatch.setattr(api, "prepare_metrics_directory", prepare)
    monkeypatch.setattr(
        api,
        "remove_metrics_directory",
        lambda directory: order.append(f"removed:{directory == made}"),
    )

    cli.serve()

    assert order == ["configured", "prepared", "served", "removed:True"]


def test_serve_removes_the_metrics_directory_when_the_server_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A crash still cleans up."""
    from app.platform.config import api

    removed: list[object] = []

    class FakeGranian:
        def __init__(self, **kwargs: object) -> None:
            pass

        def serve(self) -> None:
            raise RuntimeError

    monkeypatch.setattr("granian.Granian", FakeGranian)
    monkeypatch.setattr(api, "prepare_metrics_directory", lambda: "dir")
    monkeypatch.setattr(api, "remove_metrics_directory", removed.append)

    with pytest.raises(RuntimeError):
        cli.serve()

    assert removed == ["dir"]


def _skip_migration_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the database lock, which these tests have no database for."""
    from contextlib import asynccontextmanager

    from app.entrypoints.cli import backups

    @asynccontextmanager
    async def no_lock(*_args: object) -> AsyncIterator[None]:
        yield

    monkeypatch.setattr(backups, "session_lock", no_lock)


def test_serve_migrates_before_starting_when_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`serve --migrate` applies migrations first, then starts the server."""
    from app.platform import alembic_runner

    order: list[str] = []

    class FakeGranian:
        def __init__(self, **kwargs: object) -> None:
            order.append("configured")

        def serve(self) -> None:
            order.append("served")

    monkeypatch.setattr("granian.Granian", FakeGranian)
    monkeypatch.setattr(
        alembic_runner, "upgrade", lambda revision: order.append(f"upgrade:{revision}")
    )
    _skip_migration_lock(monkeypatch)

    cli.serve(migrate=True, backup=False)

    assert order == ["upgrade:head", "configured", "served"]


def test_serve_does_not_migrate_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without `--migrate`, starting the server never touches the schema."""
    from app.platform import alembic_runner

    calls: list[str] = []

    class FakeGranian:
        def __init__(self, **kwargs: object) -> None:
            pass

        def serve(self) -> None:
            pass

    monkeypatch.setattr("granian.Granian", FakeGranian)
    monkeypatch.setattr(
        alembic_runner, "upgrade", lambda revision: calls.append(revision)
    )

    cli.serve()

    assert calls == []


def test_migrate_upgrade_enables_migration_logs_and_delegates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`migrate upgrade` turns on migration logging and calls alembic's upgrade."""
    from app.platform import alembic_runner

    calls = []
    monkeypatch.setattr(
        alembic_runner, "upgrade", lambda revision: calls.append(revision)
    )
    _skip_migration_lock(monkeypatch)
    logging.getLogger("alembic.runtime.migration").setLevel(logging.WARNING)

    result = cli.upgrade("abc123", backup=False)

    assert calls == ["abc123"]
    assert result == {
        "message": "Database upgraded",
        "revision": "abc123",
        "backup": False,
    }
    assert logging.getLogger("alembic.runtime.migration").level == logging.INFO


def test_migrate_upgrade_stays_quiet_under_quiet_and_shows_a_spinner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With `-q` the step lines stay hidden and a spinner covers the wait."""
    from app.entrypoints.cli import backups
    from app.platform import alembic_runner

    shown: list[str] = []

    @contextmanager
    def spinner(description: str) -> Iterator[None]:
        shown.append(description)
        yield

    monkeypatch.setattr(cli, "activity", spinner)
    monkeypatch.setattr(alembic_runner, "upgrade", lambda _revision: None)
    monkeypatch.setattr(backups, "upgrade_with_backup", lambda *_a, **_k: None)
    migration_logs = logging.getLogger("alembic.runtime.migration")
    migration_logs.setLevel(logging.WARNING)
    root = logging.getLogger()
    monkeypatch.setattr(root, "level", logging.ERROR)

    cli.upgrade("head", backup=False)

    assert shown == ["Upgrading the database"]
    assert migration_logs.level == logging.WARNING


def test_migrate_downgrade_enables_migration_logs_and_delegates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`migrate downgrade` turns on migration logging and calls alembic's downgrade."""
    from app.platform import alembic_runner

    calls = []
    monkeypatch.setattr(
        alembic_runner, "downgrade", lambda revision: calls.append(revision)
    )
    logging.getLogger("alembic.runtime.migration").setLevel(logging.WARNING)

    result = cli.downgrade("abc123")

    assert calls == ["abc123"]
    assert result["revision"] == "abc123"
    assert logging.getLogger("alembic.runtime.migration").level == logging.INFO


def test_migrate_revision_delegates_to_alembic(monkeypatch: pytest.MonkeyPatch) -> None:
    """`migrate revision` delegates to alembic's revision creation."""
    from app.platform import alembic_runner

    calls = []
    monkeypatch.setattr(
        alembic_runner,
        "make_revision",
        lambda message, *, autogenerate: calls.append((message, autogenerate)),
    )

    result = cli.revision("add widgets table", autogenerate=False)

    assert calls == [("add widgets table", False)]
    assert result["description"] == "add widgets table"


def test_schema_dump_writes_the_openapi_schema(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`schema dump` writes the app's OpenAPI schema as indented JSON."""
    from app.entrypoints import api

    schema: dict[str, object] = {
        "openapi": "3.1.0",
        "info": {
            "title": "Menagerist",
            "version": "0.2026.11.1.dev34",
            "license": {
                "name": "MIT",
                "url": "https://example.test/blob/abc123/LICENSE",
            },
        },
    }

    class FakeApp:
        def openapi(self) -> dict[str, object]:
            return schema

    monkeypatch.setattr(api, "create_app", lambda: FakeApp())
    output = tmp_path / "openapi.json"

    result = cli.dump(output=output)

    # Build details are dropped so the committed file does not change per commit.
    assert json.loads(output.read_text()) == {
        "openapi": "3.1.0",
        "info": {
            "title": "Menagerist",
            "version": "0.0.0",
            "license": {"name": "MIT"},
        },
    }
    assert output.read_text().endswith("}\n")
    assert result["output"] == output
    assert result["size"] == output.stat().st_size


def test_schema_dump_with_version_keeps_the_build_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`--with-version` keeps the build details and rejects `--check`."""
    from app.entrypoints import api

    class FakeApp:
        def openapi(self) -> dict[str, object]:
            return {
                "info": {
                    "title": "Menagerist",
                    "version": "0.2026.11.1.dev34",
                    "license": {"name": "MIT", "url": "https://example.test/LICENSE"},
                }
            }

    monkeypatch.setattr(api, "create_app", lambda: FakeApp())
    output = tmp_path / "openapi.json"

    cli.dump(output=output, with_version=True)

    info = json.loads(output.read_text())["info"]
    assert info["version"] == "0.2026.11.1.dev34"
    assert info["license"]["url"] == "https://example.test/LICENSE"
    with pytest.raises(SystemExit, match="drop --with-version"):
        cli.dump(output=output, check=True, with_version=True)


def test_schema_dump_check_reports_a_stale_or_missing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`schema dump --check` passes only when the file matches and never writes."""
    from app.entrypoints import api

    schema: dict[str, object] = {"openapi": "3.1.0", "info": {"title": "Menagerist"}}

    class FakeApp:
        def openapi(self) -> dict[str, object]:
            return schema

    monkeypatch.setattr(api, "create_app", lambda: FakeApp())
    output = tmp_path / "openapi.json"

    with pytest.raises(SystemExit, match="poe dump-schema"):
        cli.dump(output=output, check=True)
    assert not output.exists()

    cli.dump(output=output)
    assert cli.dump(output=output, check=True)["output"] == output

    output.write_text("{}\n")
    with pytest.raises(SystemExit, match="poe dump-schema"):
        cli.dump(output=output, check=True)
    assert output.read_text() == "{}\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A scratch repository root holding the tracked Compose file for the docs."""
    repo = Path(__file__).resolve().parents[4]
    (tmp_path / "compose.yaml").write_bytes((repo / "compose.yaml").read_bytes())
    return tmp_path


def test_settings_docs_writes_both_files_under_the_root(root: Path) -> None:
    """`settings docs` creates `.env.example` and `docs/settings.md` where asked."""
    result = cli.settings_docs(root=root)

    assert result["updated"] == [".env.example", "docs/settings.md"]
    assert "MENAGERIST_MEDIA_STORAGE_PATH" in (root / ".env.example").read_text()
    assert (root / "docs/settings.md").read_text().startswith("# Settings reference")


def test_settings_docs_leaves_current_files_alone(root: Path) -> None:
    """A second run changes nothing and `--check` agrees."""
    cli.settings_docs(root=root)

    assert cli.settings_docs(root=root)["updated"] == []
    checked = cli.settings_docs(root=root, check=True)
    assert str(checked["message"]).endswith("up to date")


def test_settings_docs_check_names_the_stale_file_and_writes_nothing(
    root: Path,
) -> None:
    """A hand-edited or missing file fails the check without being overwritten."""
    cli.settings_docs(root=root)
    edited = root / "docs/settings.md"
    edited.write_text("edited by hand\n")
    (root / ".env.example").unlink()

    with pytest.raises(SystemExit, match=r"\.env\.example, docs/settings\.md"):
        cli.settings_docs(root=root, check=True)

    assert edited.read_text() == "edited by hand\n"
    assert not (root / ".env.example").exists()


def test_identity_commands_are_registered_with_the_real_claim_wired() -> None:
    """`identity` is a command group and first-run setup claims across modules."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.entrypoints.api.shared.bridges.claim_existing_data import ClaimExistingData
    from app.modules.identity.adapters.cli import identity_app

    assert "identity" in cli.app
    assert isinstance(
        identity_app._claim_builder(AsyncSession()),  # no connection is opened
        ClaimExistingData,
    )


def test_cli_wires_the_real_claim_bridge() -> None:
    """The identity commands must not fall back to the fail-closed default."""
    from app.modules.identity.adapters.cli import identity_app

    assert identity_app._claim_builder is cli._claim_existing_data


# Long-running or interactive: they run until stopped and have no result to show.
_NO_RESULT = {"serve", "worker", "help"}


def _leaf_commands(
    app: Any,  # noqa: ANN401 - cyclopts keeps its command registry untyped
    prefix: str = "",
) -> Iterator[tuple[str, Callable[..., object]]]:
    for name, sub in sorted(app._commands.items()):
        if name.startswith("-"):
            continue
        path = f"{prefix} {name}".strip()
        if any(not child.startswith("-") for child in sub._commands):
            yield from _leaf_commands(sub, path)
        elif sub.default_command is not None:
            yield path, sub.default_command


def test_every_command_returns_a_result_for_the_root_app_to_show() -> None:
    """A command that only logs is invisible to people; its result is shown for it."""
    commands = dict(_leaf_commands(cli.app))
    assert commands, "no commands were found"
    silent = [
        name
        for name, command in commands.items()
        if name not in _NO_RESULT
        and inspect.signature(command).return_annotation in {None, "None"}
    ]
    assert silent == [], f"these commands return nothing to show: {silent}"

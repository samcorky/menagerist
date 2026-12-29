"""The start-up checks: no administrator, unusable storage and open CORS."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Annotated

import pytest
from pydantic import Field, TypeAdapter
from starlette.testclient import TestClient
from structlog.testing import capture_logs

from app.entrypoints.api import create_app, startup
from app.modules.identity.adapters.persistence.in_memory_api_token_repository import (
    InMemoryApiTokenRepository,
)
from app.modules.identity.adapters.persistence.in_memory_device_repository import (
    InMemoryDeviceRepository,
)
from app.modules.identity.adapters.persistence.in_memory_session_repository import (
    InMemorySessionRepository,
)
from app.modules.identity.adapters.persistence.in_memory_sign_in_attempt_repository import (  # noqa: E501
    InMemorySignInAttemptRepository,
)
from app.modules.identity.adapters.persistence.in_memory_user_repository import (
    InMemoryUserRepository,
)
from app.modules.identity.domain.user import Role, User
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
    InMemorySettingValueRepository,
)
from app.modules.settings.adapters.platform.pydantic_settings_catalogue import (
    PydanticSettingsCatalogue,
)
from app.modules.settings.domain.setting import (
    Pin,
    SettingDescriptor,
    SettingScope,
    StoredSetting,
)
from app.modules.settings.ports.unit_of_work import SettingsRepos
from app.platform.app_info import load_app_info
from app.platform.config.api import CORS_OPEN_HINT
from app.platform.storage_probe import DirectoryProbe

if TYPE_CHECKING:
    from pathlib import Path

    from app.platform.storage_probe import DirectoryState


_START_UPDATE_CHECK = startup.start_update_check


class _Session:
    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


def _wire(monkeypatch: pytest.MonkeyPatch, users: InMemoryUserRepository) -> None:
    repos = IdentityRepos(
        users=users,
        sessions=InMemorySessionRepository(),
        attempts=InMemorySignInAttemptRepository(),
        tokens=InMemoryApiTokenRepository(),
        devices=InMemoryDeviceRepository(),
    )
    monkeypatch.setattr(startup, "get_session_factory", lambda: _Session)
    monkeypatch.setattr(startup, "build_identity_repos", lambda _session: repos)


def _user(role: Role, *, disabled: bool = False) -> User:
    user = User.create(
        username=f"{role.value}-{disabled}",
        display_name="x",
        password_hash="h",
        now=datetime.now(UTC),
        role=role,
    )
    user.disabled = disabled
    return user


async def test_warns_once_when_there_is_no_administrator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty database logs the one warning, with the way out."""
    _wire(monkeypatch, InMemoryUserRepository())

    with capture_logs() as logs:
        await startup.warn_if_no_administrator()

    warnings = [entry for entry in logs if entry["log_level"] == "warning"]
    assert [entry["event"] for entry in warnings] == [startup.NO_ADMINISTRATOR_WARNING]
    assert "/setup" in startup.NO_ADMINISTRATOR_WARNING
    assert "menagerist identity account create --role admin" in (
        startup.NO_ADMINISTRATOR_WARNING
    )


async def test_members_and_disabled_administrators_do_not_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without an enabled administrator the warning still appears."""
    users = InMemoryUserRepository()
    await users.add(_user(Role.MEMBER))
    await users.add(_user(Role.ADMIN, disabled=True))
    _wire(monkeypatch, users)

    with capture_logs() as logs:
        await startup.warn_if_no_administrator()

    assert [entry["log_level"] for entry in logs] == ["warning"]


async def test_stays_quiet_when_an_administrator_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No warning once someone can administer the server."""
    users = InMemoryUserRepository()
    await users.add(_user(Role.ADMIN))
    _wire(monkeypatch, users)

    with capture_logs() as logs:
        await startup.warn_if_no_administrator()

    assert logs == []


async def test_an_unreachable_database_is_not_a_startup_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check is skipped, with no warning, if the query fails."""

    def broken() -> object:
        raise ConnectionError("no database")

    monkeypatch.setattr(startup, "get_session_factory", broken)

    with capture_logs() as logs:
        await startup.warn_if_no_administrator()

    assert [entry["log_level"] for entry in logs] == ["debug"]


@pytest.mark.parametrize("storage", ["media", "backup", "staging"])
@pytest.mark.parametrize("state", ["not-writable", "missing"])
async def test_warns_when_storage_cannot_be_used(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    storage: str,
    state: DirectoryState,
) -> None:
    """Each unusable storage path logs bind-mount guidance at warning level."""
    monkeypatch.setattr(
        startup,
        "get_media_settings",
        lambda: SimpleNamespace(storage_path=tmp_path / "media"),
    )
    monkeypatch.setattr(
        startup,
        "get_backup_settings",
        lambda: SimpleNamespace(
            path=tmp_path / "backup",
            staging_path=tmp_path / "staging" if storage == "staging" else None,
        ),
    )

    def probe(path: Path) -> DirectoryProbe:
        return DirectoryProbe(
            state=state if path.name == storage else "writable", free_bytes=1024
        )

    monkeypatch.setattr(
        startup,
        "probe_directory",
        probe,
    )

    with capture_logs() as logs:
        await startup.warn_if_storage_not_writable()

    warnings = [entry for entry in logs if entry["log_level"] == "warning"]
    assert len(warnings) == 1
    assert str(tmp_path / storage) in warnings[0]["event"]
    if state == "not-writable":
        assert "chown 1000:1000 <host directory>" in warnings[0]["event"]
    else:
        assert "Mount a volume or directory there" in warnings[0]["event"]


async def test_stays_quiet_when_media_storage_is_writable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A writable media directory, pictures folder included, needs no warning."""
    (tmp_path / "avatars").mkdir()
    monkeypatch.setattr(
        startup,
        "get_media_settings",
        lambda: SimpleNamespace(storage_path=tmp_path),
    )
    monkeypatch.setattr(
        startup,
        "get_backup_settings",
        lambda: SimpleNamespace(path=tmp_path, staging_path=None),
    )

    with capture_logs() as logs:
        await startup.warn_if_storage_not_writable()

    assert logs == []


async def test_probe_errors_are_skipped_at_debug_level(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A probe exception is logged for diagnostics without failing startup."""

    def broken(_path: Path) -> object:
        raise OSError("unavailable")

    monkeypatch.setattr(
        startup,
        "get_media_settings",
        lambda: SimpleNamespace(storage_path=tmp_path),
    )
    monkeypatch.setattr(startup, "probe_directory", broken)

    with capture_logs() as logs:
        await startup.warn_if_storage_not_writable()

    # Media, its pictures folder and backups.
    assert [entry["log_level"] for entry in logs] == ["debug", "debug", "debug"]


@pytest.mark.parametrize(
    ("origins", "warns"),
    [
        (["*"], True),
        (["https://a.example", "*"], True),
        ([], False),
        (["https://a.example"], False),
    ],
)
async def test_warns_only_when_cors_allows_any_origin(
    monkeypatch: pytest.MonkeyPatch, origins: list[str], warns: bool
) -> None:
    """Only a `*` is worth a warning; empty and explicit lists stay quiet."""
    monkeypatch.setattr(
        startup, "get_api_settings", lambda: SimpleNamespace(cors_origins=origins)
    )

    with capture_logs() as logs:
        await startup.warn_if_cors_open()

    if warns:
        assert [(e["log_level"], e["event"]) for e in logs] == [
            ("warning", CORS_OPEN_HINT)
        ]
    else:
        assert logs == []


def test_logs_the_build_that_is_starting() -> None:
    """One INFO line names the version and commit before anything else."""
    with capture_logs() as logs:
        startup.log_build_info()

    assert [(e["log_level"], e["event"]) for e in logs] == [("info", "starting")]
    assert logs[0]["version"] == load_app_info().version


def test_the_application_lifespan_runs_the_check_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Starting the app runs both checks once, before serving."""
    calls: list[str] = []

    async def fake_storage() -> None:
        calls.append("storage")

    async def fake_cors() -> None:
        calls.append("cors")

    async def fake_administrator() -> None:
        calls.append("checked")

    monkeypatch.setattr(startup, "warn_if_storage_not_writable", fake_storage)
    monkeypatch.setattr(startup, "warn_if_cors_open", fake_cors)
    monkeypatch.setattr(startup, "warn_if_no_administrator", fake_administrator)

    with TestClient(create_app()) as client:
        assert calls == ["storage", "cors", "checked"]
        client.get("/api/health")

    assert calls == ["storage", "cors", "checked"]


@pytest.mark.parametrize(
    ("check_enabled", "check_on_startup", "runs"),
    [(True, True, True), (True, False, False), (False, True, False)],
)
async def test_the_update_check_runs_at_start_up_only_when_both_switches_allow(
    monkeypatch: pytest.MonkeyPatch,
    *,
    check_enabled: bool,
    check_on_startup: bool,
    runs: bool,
) -> None:
    """Start-up looks for updates in the background unless a switch is off."""
    calls: list[object] = []

    async def fake_check(actor: object) -> None:
        calls.append(actor)

    monkeypatch.setattr(
        startup,
        "get_release_settings",
        lambda: SimpleNamespace(
            check_enabled=check_enabled, check_on_startup=check_on_startup
        ),
    )
    monkeypatch.setattr(
        "app.modules.system.adapters.scheduling.jobs.check_for_updates", fake_check
    )

    task = _START_UPDATE_CHECK()
    if task is not None:
        await task

    assert (task is not None) is runs
    assert len(calls) == int(runs)


async def test_a_failed_start_up_update_check_is_logged_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Start-up never fails because the release source could not be reached."""

    async def failing_check(_actor: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(
        startup,
        "get_release_settings",
        lambda: SimpleNamespace(check_enabled=True, check_on_startup=True),
    )
    monkeypatch.setattr(
        "app.modules.system.adapters.scheduling.jobs.check_for_updates",
        failing_check,
    )

    with capture_logs() as logs:
        task = _START_UPDATE_CHECK()
        assert task is not None
        await task

    assert [(e["log_level"], e["event"]) for e in logs] == [
        ("warning", "startup update check failed")
    ]


async def test_the_lifespan_starts_and_cancels_the_update_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The background check is started before serving and cancelled on shutdown."""
    started = asyncio.Event()

    async def slow() -> None:
        started.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(startup, "warn_if_storage_not_writable", _noop)
    monkeypatch.setattr(startup, "warn_if_cors_open", _noop)
    monkeypatch.setattr(startup, "warn_if_no_administrator", _noop)
    task = asyncio.create_task(slow())
    monkeypatch.setattr(startup, "start_update_check", lambda: task)

    async with startup.lifespan(create_app()):
        await started.wait()
        assert not task.done()

    await asyncio.sleep(0)
    assert task.cancelled()


async def _noop() -> None:
    return None


async def test_ensure_avatar_directory_creates_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A fresh install gets its pictures folder, so the status check finds it."""
    (tmp_path / "media").mkdir()
    monkeypatch.setattr(
        startup,
        "get_media_settings",
        lambda: SimpleNamespace(storage_path=tmp_path / "media"),
    )
    await startup.ensure_avatar_directory()
    assert (tmp_path / "media" / "avatars").is_dir()


async def test_ensure_avatar_directory_leaves_a_missing_media_path_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unmounted media volume is still reported, not papered over by a mkdir."""
    monkeypatch.setattr(
        startup,
        "get_media_settings",
        lambda: SimpleNamespace(storage_path=tmp_path / "media"),
    )
    await startup.ensure_avatar_directory()
    assert not (tmp_path / "media").exists()


async def test_ensure_avatar_directory_failure_is_not_a_startup_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unwritable media path is reported by the storage warning, not here."""
    blocker = tmp_path / "media"
    blocker.write_text("a file where the folder should be")
    monkeypatch.setattr(
        startup, "get_media_settings", lambda: SimpleNamespace(storage_path=blocker)
    )
    with capture_logs() as logs:
        await startup.ensure_avatar_directory()
    assert not [entry for entry in logs if entry["log_level"] == "warning"]


def _settings_catalogue(*, pinned: bool = False) -> PydanticSettingsCatalogue:
    descriptors = [
        SettingDescriptor(
            key=f"backup.{key}",
            group="backup",
            title=key,
            description=None,
            scope=SettingScope.INSTANCE,
            restart_required=False,
            default=default,
            env_name=f"MENAGERIST_BACKUP_{key.upper()}",
        )
        for key, default in (("keep_last", 7), ("schedule", "0 3 * * *"))
    ]
    adapters: dict[str, TypeAdapter[object]] = {
        "backup.keep_last": TypeAdapter(Annotated[int, Field(ge=1)]),
        "backup.schedule": TypeAdapter(str),
    }
    pins = (
        {"backup.schedule": Pin(env_name="MENAGERIST_BACKUP_SCHEDULE", value="")}
        if pinned
        else {}
    )
    return PydanticSettingsCatalogue(descriptors, adapters, pins)


async def _wire_saved(
    monkeypatch: pytest.MonkeyPatch,
    saved: dict[str, object],
    *,
    pinned: bool = False,
) -> None:
    repo = InMemorySettingValueRepository()
    for key, value in saved.items():
        await repo.save(
            StoredSetting.create(
                scope=SettingScope.INSTANCE,
                owner_id=None,
                key=key,
                value=value,  # type: ignore[arg-type]
                updated_by=None,
            )
        )
    monkeypatch.setattr(startup, "get_session_factory", lambda: _Session)
    monkeypatch.setattr(
        startup, "build_settings_repos", lambda _session: SettingsRepos(values=repo)
    )
    monkeypatch.setattr(
        startup, "get_settings_catalogue", lambda: _settings_catalogue(pinned=pinned)
    )


def test_the_start_up_settings_lines_say_they_are_the_deployment_s() -> None:
    """Each group's line says it is the deployment's, which saved settings override."""
    with capture_logs() as logs:
        startup.log_instance_settings()
    groups = [entry for entry in logs if entry["event"] == "settings"]
    assert groups
    assert all(entry["layer"] == "deployment" for entry in groups)
    assert all(entry["overridden_by"] == "saved settings" for entry in groups)


async def test_logs_each_saved_setting_in_force(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each saved value in force gets one line, with where it came from."""
    await _wire_saved(
        monkeypatch, {"backup.keep_last": 12, "backup.schedule": "0 3 * * *"}
    )
    with capture_logs() as logs:
        await startup.log_saved_settings()
    assert logs == [
        {
            "event": "saved setting",
            "log_level": "info",
            "key": "backup.keep_last",
            "value": 12,
            "source": "instance",
        }
    ]


async def test_says_so_when_nothing_saved_overrides_the_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With nothing saved, one line says the deployment's values stand."""
    await _wire_saved(monkeypatch, {})
    with capture_logs() as logs:
        await startup.log_saved_settings()
    assert [(e["event"], e["log_level"]) for e in logs] == [
        ("no saved settings override the deployment's", "info")
    ]


async def test_warns_of_a_saved_setting_the_deployment_pins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A saved value the deployment overrules is a warning, naming the variable."""
    await _wire_saved(monkeypatch, {"backup.schedule": "0 4 * * *"}, pinned=True)
    with capture_logs() as logs:
        await startup.log_saved_settings()
    assert logs == [
        {
            "event": "saved setting not applied: the deployment sets it",
            "log_level": "warning",
            "key": "backup.schedule",
            "value": "0 4 * * *",
            "env_name": "MENAGERIST_BACKUP_SCHEDULE",
        }
    ]


async def test_warns_of_a_saved_setting_that_is_no_longer_valid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A saved value that no longer validates is a warning."""
    await _wire_saved(monkeypatch, {"backup.keep_last": 0})
    with capture_logs() as logs:
        await startup.log_saved_settings()
    assert [(e["event"], e["log_level"], e["key"], e["applies"]) for e in logs] == [
        (
            "saved setting not applied: no longer valid",
            "warning",
            "backup.keep_last",
            "default",
        )
    ]


async def test_an_unreachable_database_leaves_the_saved_settings_unread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A database not reachable yet is said once and does not stop start-up."""

    def broken() -> object:
        raise ConnectionError("no database")

    monkeypatch.setattr(startup, "get_session_factory", broken)
    with capture_logs() as logs:
        await startup.log_saved_settings()
    shown = [e for e in logs if e["log_level"] != "debug"]
    assert [(e["event"], e["log_level"]) for e in shown] == [
        ("saved settings not read: the database could not be reached", "info")
    ]

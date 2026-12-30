import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import structlog

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.process_metrics import saving_process_metrics
from app.entrypoints.api.shared.settings_reader import get_settings_catalogue
from app.modules.identity.adapters.persistence.unit_of_work import build_identity_repos
from app.modules.identity.application.has_administrator import (
    HasAdministrator,
    HasAdministratorQuery,
)
from app.modules.settings.adapters.persistence.unit_of_work import build_settings_repos
from app.modules.settings.application.list_saved_settings import (
    ListSavedSettings,
    ListSavedSettingsQuery,
    SavedSettingOutcome,
)
from app.platform.app_info import load_app_info
from app.platform.config import INSTANCE_SETTINGS
from app.platform.config.api import CORS_OPEN_HINT, get_api_settings
from app.platform.config.backup import get_backup_settings
from app.platform.config.media import get_media_settings
from app.platform.config.release import get_release_settings
from app.platform.database import get_session_factory
from app.platform.storage_probe import (
    avatar_directory,
    hint,
    probe_directory,
    storage_directories,
)
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fastapi import FastAPI

logger = structlog.get_logger()

NO_ADMINISTRATOR_WARNING = (
    "No administrator exists yet: open /setup or run "
    + "`menagerist identity account create --role admin`"
)


async def warn_if_no_administrator() -> None:
    """Log one warning when no enabled administrator exists.

    A database that cannot be reached yet is not a startup error: the check is
    skipped (readiness already reports the database).
    """
    try:
        async with get_session_factory()() as session:
            exists = await HasAdministrator(
                build_identity_repos(session), get_access_guard()
            ).handle(HasAdministratorQuery(), SYSTEM_ACTOR)
    except Exception:
        logger.debug("administrator check skipped", exc_info=True)
        return
    if not exists:
        logger.warning(NO_ADMINISTRATOR_WARNING)


async def ensure_avatar_directory() -> None:
    """Create the pictures folder, so a fresh install does not report it missing.

    A failure is left to `warn_if_storage_not_writable`, which explains it.
    """
    path = avatar_directory(get_media_settings())
    try:
        # Only inside an existing media folder: a missing one is an unmounted volume,
        # which `warn_if_storage_not_writable` must still report.
        await asyncio.to_thread(path.mkdir, exist_ok=True)
    except OSError:
        logger.debug("pictures folder not created", path=str(path), exc_info=True)


async def warn_if_storage_not_writable() -> None:
    """Log a warning for each configured storage directory that cannot be used."""
    directories = storage_directories(get_media_settings(), get_backup_settings())
    for path in directories.values():
        try:
            probe = await asyncio.to_thread(probe_directory, path)
        except Exception:
            logger.debug("storage check skipped", path=str(path), exc_info=True)
            continue
        message = hint(path, probe.state)
        if message is not None:
            logger.warning(message)


async def warn_if_cors_open() -> None:
    """Log one warning when `MENAGERIST_API_CORS_ORIGINS` allows any origin."""
    if "*" in get_api_settings().cors_origins:
        logger.warning(CORS_OPEN_HINT)


def start_update_check() -> asyncio.Task[None] | None:
    """Look for a newer release in the background, without delaying start-up.

    The use case skips the request when the last attempt is recent, so restarts in
    quick succession do not repeat it. A failure is only logged.
    """
    settings = get_release_settings()
    if not (settings.check_enabled and settings.check_on_startup):
        return None
    return asyncio.create_task(_check_for_updates_quietly())


async def _check_for_updates_quietly() -> None:
    from app.modules.system.adapters.scheduling.jobs import check_for_updates

    try:
        await check_for_updates(SYSTEM_ACTOR)
    except Exception:
        logger.warning("startup update check failed", exc_info=True)


def log_build_info() -> None:
    """Log which build is starting, so logs alone say what was running."""
    logger.info("starting", **load_app_info().log_fields())


def log_instance_settings() -> None:
    """Log each settings group once at INFO; never prevents start-up.

    These are the deployment's values (environment and defaults). Settings saved in
    the app can override them; `log_saved_settings` logs those next.
    """
    for getter in INSTANCE_SETTINGS:
        try:
            settings = getter()
            logger.info(
                "settings",
                group=type(settings).__name__,
                layer="deployment",
                overridden_by="saved settings",
                values=settings.model_dump(mode="json"),
                sources=settings.sources(),
            )
        except Exception:
            logger.debug("settings logging skipped", exc_info=True)


async def log_saved_settings() -> None:
    """Log the saved instance settings that differ from the deployment's, once.

    A database that cannot be reached yet is not a start-up error: say so and go on.
    """
    try:
        async with get_session_factory()() as session:
            saved = await ListSavedSettings(
                build_settings_repos(session).values,
                get_access_guard(),
                get_settings_catalogue(),
            ).handle(ListSavedSettingsQuery(), SYSTEM_ACTOR)
    except Exception:
        logger.info("saved settings not read: the database could not be reached")
        logger.debug("saved settings read failed", exc_info=True)
        return
    if not saved:
        logger.info("no saved settings override the deployment's")
    for setting in saved:
        match setting.outcome:
            case SavedSettingOutcome.APPLIED:
                logger.info(
                    "saved setting",
                    key=setting.key,
                    value=setting.value,
                    source="instance",
                )
            case SavedSettingOutcome.PINNED:
                logger.warning(
                    "saved setting not applied: the deployment sets it",
                    key=setting.key,
                    value=setting.value,
                    env_name=setting.env_name,
                )
            case SavedSettingOutcome.INVALID:
                logger.warning(
                    "saved setting not applied: no longer valid",
                    key=setting.key,
                    value=setting.value,
                    applies="default",
                )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Run start-up checks once per worker, then serve."""
    log_build_info()
    log_instance_settings()
    await log_saved_settings()
    await ensure_avatar_directory()
    await warn_if_storage_not_writable()
    await warn_if_cors_open()
    await warn_if_no_administrator()
    update_check = start_update_check()
    # Each web worker is its own process, so each saves its own counts.
    async with saving_process_metrics(f"web-{uuid.uuid7()}"):
        yield
    if update_check is not None:
        update_check.cancel()

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.attach_target_access import (
    get_attach_target_access,
)
from app.entrypoints.api.shared.bridges.media_history import build_item_history
from app.entrypoints.api.shared.bridges.media_item_links import get_media_item_links
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.entrypoints.api.shared.settings_reader import get_settings_reader
from app.modules.media.adapters.imaging.pillow_processor import PillowImageProcessor
from app.modules.media.adapters.persistence.unit_of_work import (
    build_media_repos,
    create_media_uow,
)
from app.modules.media.adapters.policy.content_type_attachment_policy import (
    ContentTypeAttachmentPolicy,
)
from app.modules.media.adapters.sniffing.filetype_sniffer import FiletypeSniffer
from app.modules.media.adapters.storage.local_filesystem import (
    LocalFilesystemMediaStorage,
)
from app.modules.media.application.attach_media import AttachMedia
from app.modules.media.application.clear_media_cover import ClearMediaCover
from app.modules.media.application.delete_media import DeleteMedia
from app.modules.media.application.detach_media import DetachMedia
from app.modules.media.application.fetch_and_attach_media import FetchAndAttachMedia
from app.modules.media.application.get_media import GetMedia
from app.modules.media.application.get_media_location import GetMediaLocation
from app.modules.media.application.list_node_media import ListNodeMedia
from app.modules.media.application.remove_media_location import RemoveMediaLocation
from app.modules.media.application.set_media_cover import SetMediaCover
from app.modules.media.application.set_media_set import SetMediaSet
from app.modules.media.application.setting_keys import REMOVE_PHOTO_LOCATION
from app.modules.media.application.stage_media import StageMedia
from app.modules.media.application.undo_media_change import UndoMediaChange
from app.modules.media.application.update_media import UpdateMedia
from app.modules.media.application.upload_and_attach_media import UploadAndAttachMedia
from app.modules.media.ports.attach_target_access import AttachTargetAccess
from app.modules.media.ports.attachment_policy import AttachmentPolicyPort
from app.modules.media.ports.image_processor import ImageProcessorPort
from app.modules.media.ports.item_links import ItemLinks
from app.modules.media.ports.media_storage import MediaStoragePort
from app.modules.media.ports.unit_of_work import MediaRepos, MediaUnitOfWork
from app.platform.config.media import MediaSettings, get_media_settings
from app.platform.database import get_session_factory
from app.platform.outbound_http import outbound_http
from app.shared_kernel.access_guard import AccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.outbound_http import OutboundHttp
from app.shared_kernel.settings import SettingsReader


def get_media_uow(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> MediaUnitOfWork:
    return create_media_uow(session_factory, build_item_history)


async def get_media_repos(
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> AsyncIterator[MediaRepos]:
    """Return a read-only repository bundle over the media tables, for queries."""
    async with session_factory() as session:
        yield build_media_repos(session)


def get_media_storage(
    settings: Annotated[MediaSettings, Depends(get_media_settings)],
) -> MediaStoragePort:
    return LocalFilesystemMediaStorage(settings.storage_path)


def get_attachment_policy() -> AttachmentPolicyPort:
    return ContentTypeAttachmentPolicy()


def get_image_processor() -> ImageProcessorPort:
    return PillowImageProcessor()


def get_stage_media_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    image_processor: Annotated[ImageProcessorPort, Depends(get_image_processor)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> StageMedia:
    return StageMedia(uow, guard, storage, image_processor)


async def get_removes_photo_location(
    actor: Annotated[Actor, Depends(get_current_actor)],
    reader: Annotated[SettingsReader, Depends(get_settings_reader)],
) -> bool:
    """Whether this person wants the location taken out of what they upload."""
    return await reader.get(REMOVE_PHOTO_LOCATION, user_id=actor.id)


def get_media_location_use_case(
    repos: Annotated[MediaRepos, Depends(get_media_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    image_processor: Annotated[ImageProcessorPort, Depends(get_image_processor)],
) -> GetMediaLocation:
    return GetMediaLocation(repos, guard, storage, image_processor)


def get_remove_media_location_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    image_processor: Annotated[ImageProcessorPort, Depends(get_image_processor)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> RemoveMediaLocation:
    return RemoveMediaLocation(uow, guard, storage, image_processor)


def get_get_media_use_case(
    repos: Annotated[MediaRepos, Depends(get_media_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> GetMedia:
    return GetMedia(repos, guard)


def get_update_media_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> UpdateMedia:
    return UpdateMedia(uow, guard)


def get_delete_media_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
) -> DeleteMedia:
    return DeleteMedia(uow, guard, storage)


def get_attach_media_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    attachment_policy: Annotated[AttachmentPolicyPort, Depends(get_attachment_policy)],
    targets: Annotated[AttachTargetAccess, Depends(get_attach_target_access)],
) -> AttachMedia:
    return AttachMedia(uow, guard, storage, attachment_policy, targets)


def get_detach_media_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
) -> DetachMedia:
    return DetachMedia(uow, guard, storage)


def get_set_media_cover_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> SetMediaCover:
    return SetMediaCover(uow, guard)


def get_set_media_set_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> SetMediaSet:
    return SetMediaSet(uow, guard)


def get_clear_media_cover_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ClearMediaCover:
    return ClearMediaCover(uow, guard)


def get_undo_media_change_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    attach: Annotated[AttachMedia, Depends(get_attach_media_use_case)],
    detach: Annotated[DetachMedia, Depends(get_detach_media_use_case)],
    update: Annotated[UpdateMedia, Depends(get_update_media_use_case)],
    set_cover: Annotated[SetMediaCover, Depends(get_set_media_cover_use_case)],
    clear_cover: Annotated[ClearMediaCover, Depends(get_clear_media_cover_use_case)],
) -> UndoMediaChange:
    return UndoMediaChange(
        uow,
        guard,
        attach=attach,
        detach=detach,
        update=update,
        set_cover=set_cover,
        clear_cover=clear_cover,
    )


def get_upload_and_attach_use_case(
    uow: Annotated[MediaUnitOfWork, Depends(get_media_uow)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    storage: Annotated[MediaStoragePort, Depends(get_media_storage)],
    attachment_policy: Annotated[AttachmentPolicyPort, Depends(get_attachment_policy)],
    image_processor: Annotated[ImageProcessorPort, Depends(get_image_processor)],
    targets: Annotated[AttachTargetAccess, Depends(get_attach_target_access)],
) -> UploadAndAttachMedia:
    return UploadAndAttachMedia(
        uow, guard, storage, attachment_policy, image_processor, targets
    )


def get_link_fetcher() -> OutboundHttp:
    """The outbound client a linked file is fetched through."""
    return outbound_http()


def get_fetch_and_attach_use_case(
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    links: Annotated[ItemLinks, Depends(get_media_item_links)],
    http: Annotated[OutboundHttp, Depends(get_link_fetcher)],
    upload: Annotated[UploadAndAttachMedia, Depends(get_upload_and_attach_use_case)],
) -> FetchAndAttachMedia:
    return FetchAndAttachMedia(guard, links, http, FiletypeSniffer(), upload)


def get_list_node_media_use_case(
    repos: Annotated[MediaRepos, Depends(get_media_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
) -> ListNodeMedia:
    return ListNodeMedia(repos, guard)

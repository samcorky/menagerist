import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    PicturesNotSavableError,
)
from app.modules.enrichment.ports.item_pictures import SavedPicture
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import UseCase

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.modules.enrichment.ports.item_pictures import ItemPictures
    from app.modules.enrichment.ports.item_types import ItemTypes
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()

_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}


@dataclass(kw_only=True)
class SaveSourcePictureCommand:
    """Request to keep one of a source's pictures as an item's own file."""

    item_id: uuid.UUID
    provider: str
    ref: str
    field_key: str | None
    as_cover: bool
    # The applied review this is kept for, to be undone together with it.
    group_id: uuid.UUID | None = None


class SaveSourcePicture(UseCase[SaveSourcePictureCommand, uuid.UUID]):
    """Fetch a source's picture at the size worth keeping and attach it to an item.

    Only where the source's terms allow it (`ProviderInfo.pictures_saveable`), and the
    source must be turned on. Whether the item may be changed, and the file's size and
    type, are checked as for any upload when it is attached.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_WRITE)

    def __init__(
        self,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        pictures: ItemPictures,
        item_types: ItemTypes,
    ) -> None:
        """Initialise with the guard, registry, settings, file keeper and items."""
        self._guard = guard
        self._registry = registry
        self._settings = settings
        self._pictures = pictures
        self._item_types = item_types

    async def _handle(
        self, command: SaveSourcePictureCommand, actor: Actor
    ) -> uuid.UUID:
        """Fetch the large picture, attach it, and return the new file's id."""
        # The item first, so a source is never asked about one the person cannot see.
        item = await self._item_types.of_item(command.item_id, scope=self.scope(actor))
        if item is None:
            raise ItemNotFoundError(f"Item {command.item_id} not found")
        provider = await self._registry.require_enabled(
            self._settings, command.provider
        )
        if not provider.info.pictures_saveable:
            msg = f"{provider.info.label}'s terms do not allow saving its pictures."
            raise PicturesNotSavableError(msg)
        image = await provider.large_image(command.ref)
        extension = _EXTENSIONS.get(image.content_type, "jpg")
        file_id = await self._pictures.save(
            actor,
            command.item_id,
            SavedPicture(
                filename=f"{provider.info.label} {command.ref}.{extension}",
                content_type=image.content_type,
                data=image.data,
                provider=command.provider,
                ref=command.ref,
            ),
            field_key=command.field_key,
            as_cover=command.as_cover,
            group_id=command.group_id,
        )
        logger.info(
            "source picture saved",
            item_id=command.item_id,
            provider=command.provider,
            as_cover=command.as_cover,
        )
        return file_id

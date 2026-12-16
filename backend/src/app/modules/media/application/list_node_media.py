import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import structlog

from app.modules.media.application.permissions import MediaPermission
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import AttachmentKey, AttachmentTarget
from app.modules.media.ports.unit_of_work import MediaRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class ListNodeMediaQuery:
    """Request for all media assets attached to an item or a connection."""

    target_id: uuid.UUID
    target_type: AttachmentTarget = AttachmentTarget.NODE


@dataclass
class NodeMediaItem:
    """A media asset paired with its attachment slot label."""

    asset: MediaAsset
    attribute_key: AttachmentKey | None
    field_key: str | None = None


class ListNodeMedia(QueryHandler[MediaRepos, ListNodeMediaQuery, list[NodeMediaItem]]):
    """Return all media assets currently attached to an item or connection."""

    access: ClassVar[Access] = Content(MediaPermission.ITEM_READ)

    async def _handle(
        self, query: ListNodeMediaQuery, actor: Actor
    ) -> list[NodeMediaItem]:
        """Fetch attachments for the node then resolve each asset."""
        scope = self.scope(actor)
        attachments = await self._repos.attachments.list_for_target(
            query.target_type, query.target_id, scope=scope
        )
        results: list[NodeMediaItem] = []
        for att in attachments:
            asset = await self._repos.assets.get(att.asset_id, scope=scope)
            if asset is not None:
                results.append(
                    NodeMediaItem(
                        asset=asset,
                        attribute_key=att.attribute_key,
                        field_key=att.field_key,
                    )
                )
        logger.debug(
            "media listed",
            target_type=query.target_type.value,
            target_id=query.target_id,
            count=len(results),
        )
        return results

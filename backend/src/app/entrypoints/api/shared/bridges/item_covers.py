"""The graph module's view of covers: thumbnail URLs for a page of items."""

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges.graph_item_types import SessionItemTypes
from app.modules.enrichment.adapters.api.enrichment.schemas import IMAGE_PATH
from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_enrichment_repos,
    get_provider_registry,
    get_provider_settings,
)
from app.modules.enrichment.application.list_source_pictures import (
    ListSourcePictures,
    ListSourcePicturesQuery,
)
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos  # noqa: TC001
from app.modules.graph.ports.item_covers import CoverSize, CoverThumbnail, SourcePicture
from app.modules.media.adapters.api.dependencies import get_media_repos
from app.modules.media.adapters.api.media.schemas import MediaAssetResponse
from app.modules.media.application.list_node_covers import (
    ListNodeCovers,
    ListNodeCoversQuery,
)
from app.modules.media.ports.unit_of_work import MediaRepos  # noqa: TC001
from app.platform.database import get_session_factory
from app.shared_kernel.access_guard import AccessGuard  # noqa: TC001
from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.shared_kernel.actor import Actor


class MediaItemCovers:
    """Finds each item's cover through the media use case, in one lookup."""

    def __init__(
        self,
        repos: MediaRepos,
        guard: AccessGuard,
        pictures: ListSourcePictures,
    ) -> None:
        self._covers = ListNodeCovers(repos, guard)
        self._pictures = pictures

    async def thumbnails(
        self, item_ids: Sequence[uuid.UUID], actor: Actor
    ) -> dict[uuid.UUID, CoverThumbnail]:
        """Return where each item's cover thumbnail, and its larger ones, are served.

        The addresses and shapes come from the media API's own response, so they are
        built in one place. A cover is only decoration on a list, so an actor who may
        read items but not media gets the list without covers, not a refusal.
        """
        try:
            covers = await self._covers.handle(
                ListNodeCoversQuery(node_ids=list(item_ids)), actor
            )
        except ForbiddenError:
            return {}
        found: dict[uuid.UUID, CoverThumbnail] = {}
        for item_id, asset in covers.items():
            response = MediaAssetResponse.from_domain(asset)
            if response.thumbnail_url is None:
                continue
            found[item_id] = CoverThumbnail(
                url=response.thumbnail_url,
                sizes=tuple(
                    CoverSize(width=s.width, height=s.height, url=s.url)
                    for s in response.thumbnail_sizes
                ),
            )
        return found

    async def source_pictures(
        self, item_ids: Sequence[uuid.UUID], actor: Actor
    ) -> dict[uuid.UUID, SourcePicture]:
        """Return the picture a turned-on source offers for each item that has one.

        Left out, not refused, for an actor who may not read sources (see `thumbnails`).
        """
        try:
            found = await self._pictures.handle(
                ListSourcePicturesQuery(item_ids=item_ids), actor
            )
        except ForbiddenError:
            return {}
        return {
            item_id: SourcePicture(
                provider=picture.provider,
                ref=picture.ref,
                url=f"{IMAGE_PATH}/{picture.provider}/images/{picture.ref}",
            )
            for item_id, picture in found.items()
        }


def get_item_covers(
    repos: Annotated[MediaRepos, Depends(get_media_repos)],
    guard: Annotated[AccessGuard, Depends(get_access_guard)],
    enrichment: Annotated[EnrichmentRepos, Depends(get_enrichment_repos)],
    session_factory: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_factory)
    ],
) -> MediaItemCovers:
    """Provide the cover source for a request."""
    return MediaItemCovers(
        repos,
        guard,
        ListSourcePictures(
            enrichment,
            guard,
            get_provider_registry(),
            get_provider_settings(),
            SessionItemTypes(session_factory),
        ),
    )

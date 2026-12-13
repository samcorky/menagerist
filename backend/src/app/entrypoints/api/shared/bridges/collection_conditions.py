"""Graph search conditions over other modules' data: media and collections.

Graph defines the questions (`ExternalConditions`, `CollectionDefinitions`);
this bridge answers them from the media and collections tables. Both are
correlated `EXISTS` subqueries, so they use the attachment `target_id` and
membership `item_id` indexes and never ship item ids around.
"""

from typing import TYPE_CHECKING, Literal

from sqlalchemy import ColumnElement, exists, not_, select

from app.entrypoints.api.shared.bridges.enabled_sources import enabled_source_keys
from app.modules.collections.adapters.persistence.models import (
    CollectionMemberModel,
    CollectionModel,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    build_collections_repos,
)
from app.modules.collections.domain.collection import CollectionKind
from app.modules.enrichment.adapters.persistence.models import EnrichmentLinkModel
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    build_enrichment_repos,
)
from app.modules.enrichment.application.type_sources import own_or_inherited
from app.modules.enrichment.ports.item_types import TypeRef
from app.modules.graph.adapters.persistence.models import NodeModel
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.ports.collection_definitions import (
    CollectionDefinition,
    SmartCollection,
)
from app.modules.media.adapters.persistence.models import (
    MediaAssetModel,
    MediaAttachmentModel,
)
from app.modules.media.domain.media_asset import MediaStatus
from app.modules.media.domain.media_attachment import AttachmentTarget
from app.platform.orm_mixins import owned_by
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    import uuid
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.collections.ports.unit_of_work import CollectionsRepos
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.modules.graph.ports.external_conditions import TypeSourcing
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.shared_kernel.content_filter import ContentFilter

_IMAGE = "image/%"
_PAGE = 200


class SqlExternalConditions:
    """SQL predicates for the media, source picture and manual-collection conditions.

    Only the SQL side lives here: Postgres is the only SQL engine, and the
    in-memory evaluator uses `InMemoryExternalConditions` instead.
    """

    def media_predicate(
        self,
        mode: Literal["has", "none"],
        type: Literal["image", "document"] | None,
        scope: ContentFilter,
        field: str | None = None,
        cover: bool | None = None,
    ) -> ColumnElement[bool]:
        """The item has (or has no) attached, ready media owned inside `scope`.

        Any attribute key counts, with `field` only the files in that set, and with
        `cover` only the cover (true) or only the other files (false). Thumbnails
        are not separate assets, and staged or orphaned assets are not ready, so
        none of them count.
        """
        conditions = [
            MediaAssetModel.id == MediaAttachmentModel.asset_id,
            MediaAttachmentModel.target_type == AttachmentTarget.NODE.value,
            MediaAttachmentModel.target_id == NodeModel.id,
            MediaAssetModel.status == MediaStatus.ATTACHED.value,
            owned_by(MediaAssetModel, scope.user_id),
        ]
        if field is not None:
            conditions.append(MediaAttachmentModel.field_key == field)
        if cover is True:
            conditions.append(MediaAttachmentModel.attribute_key == "cover")
        elif cover is False:
            conditions.append(
                MediaAttachmentModel.attribute_key.is_distinct_from("cover")
            )
        if type == "image":
            conditions.append(MediaAssetModel.content_type.like(_IMAGE))
        elif type == "document":
            conditions.append(MediaAssetModel.content_type.not_like(_IMAGE))
        has_media = exists(
            select(1)
            .select_from(MediaAttachmentModel, MediaAssetModel)
            .where(*conditions)
        )
        return has_media if mode == "has" else not_(has_media)

    def __init__(
        self,
        enabled_sources: Callable[[], Awaitable[frozenset[str]]] | None = None,
        enrichment: EnrichmentRepos | None = None,
    ) -> None:
        self._enabled_sources = enabled_sources
        self._enrichment = enrichment

    def source_link_predicate(
        self,
        mode: Literal["has", "none"],
        scope: ContentFilter,
        providers: frozenset[str] | None = None,
    ) -> ColumnElement[bool]:
        """The item has (or has no) link of the caller's to a source's record."""
        tests = [
            EnrichmentLinkModel.item_id == NodeModel.id,
            owned_by(EnrichmentLinkModel, scope.user_id),
        ]
        if providers is not None:
            tests.append(EnrichmentLinkModel.provider.in_(providers))
        linked = exists(select(1).where(*tests))
        return linked if mode == "has" else not_(linked)

    def source_link_matches(self, *_args: object) -> bool:
        """Not available: the in-memory evaluator has its own source."""
        raise NotImplementedError

    async def sources_of_types(
        self, types: Sequence[TypeSourcing], scope: ContentFilter
    ) -> Mapping[str, frozenset[str]]:
        """Each type's sources, inherited as enriching an item inherits them."""
        if self._enrichment is None:
            return {}
        used: dict[str, frozenset[str]] = {}
        for found in types:
            ref = TypeRef(
                id=found.id,
                slug=found.slug,
                parent_id=found.parent_id,
                field_keys=frozenset(),
            )
            sources = await own_or_inherited(self._enrichment, ref, scope)
            if sources:
                used[found.slug] = frozenset(s.provider for s in sources)
        return used

    async def enabled_sources(self) -> frozenset[str] | None:
        """The sources that are turned on, or None when this was not told how to ask."""
        return None if self._enabled_sources is None else await self._enabled_sources()

    def source_picture_predicate(
        self,
        mode: Literal["has", "none"],
        scope: ContentFilter,
        providers: frozenset[str] | None = None,
    ) -> ColumnElement[bool]:
        """A match of the caller's to a source's record offers the item a picture.

        One `EXISTS` on the link's item id; the picture is the reference kept when the
        item was matched, so no source is asked.
        """
        tests = [
            EnrichmentLinkModel.item_id == NodeModel.id,
            EnrichmentLinkModel.image.is_not(None),
            owned_by(EnrichmentLinkModel, scope.user_id),
        ]
        if providers is not None:
            tests.append(EnrichmentLinkModel.provider.in_(providers))
        offered = exists(select(1).where(*tests))
        return offered if mode == "has" else not_(offered)

    def source_picture_matches(self, *_args: object) -> bool:
        """Not available: the in-memory evaluator has its own source."""
        raise NotImplementedError

    def media_matches(self, *_args: object, **_kwargs: object) -> bool:
        """Not available: the in-memory evaluator has its own source."""
        raise NotImplementedError

    def collection_predicate(
        self, collection_ids: Sequence[uuid.UUID] | None, scope: ContentFilter
    ) -> ColumnElement[bool]:
        """The item is on any of these live collections owned inside `scope`.

        With no list, on any manual collection owned inside `scope`: one subquery,
        however many collections there are.
        """
        tests = [
            CollectionModel.id == CollectionMemberModel.collection_id,
            CollectionMemberModel.item_id == NodeModel.id,
            CollectionModel.deleted_at.is_(None),
            owned_by(CollectionModel, scope.user_id),
        ]
        if collection_ids is not None:
            tests.append(CollectionMemberModel.collection_id.in_(collection_ids))
        return exists(
            select(1).select_from(CollectionMemberModel, CollectionModel).where(*tests)
        )

    def collection_matches(self, *_args: object) -> bool:
        """Not available: the in-memory evaluator has its own source."""
        raise NotImplementedError


class CollectionsDefinitions:
    """Reads a collection's kind and stored search from the collections module."""

    def __init__(self, repos: CollectionsRepos) -> None:
        self._repos = repos

    async def get(
        self, collection_id: uuid.UUID, scope: ContentFilter
    ) -> CollectionDefinition | None:
        """Return the live collection in `scope`, or None.

        A smart collection always has a definition; one without would match
        nothing.
        """
        collection = await self._repos.collections.get(collection_id, scope=scope)
        if collection is None:
            return None
        if collection.kind is CollectionKind.DYNAMIC:
            return CollectionDefinition(definition=collection.definition or {})
        return CollectionDefinition(definition=None)

    async def list_smart(self, scope: ContentFilter) -> list[SmartCollection]:
        """Return every live smart collection in `scope`, ordered by id.

        Only the smart ones are read, a page at a time: the manual ones are matched
        by one subquery and need no lookup.
        """
        found: list[SmartCollection] = []
        request = PageRequest(limit=_PAGE)
        while True:
            page = await self._repos.collections.list(
                scope=scope, page=request, kind=CollectionKind.DYNAMIC
            )
            found.extend(
                SmartCollection(id=c.id, definition=c.definition or {})
                for c in page.items
            )
            if page.next is None:
                return found
            request = PageRequest(after=page.next, limit=_PAGE)


def build_search_graph_repos(
    session: AsyncSession,
    *,
    enabled_sources: Callable[[], Awaitable[frozenset[str]]]
    | None = enabled_source_keys,
) -> GraphRepos:
    """Graph repositories whose searches understand media and collection conditions.

    `enabled_sources` says which sources are turned on, so a picture offered by one that
    is off is not counted; asked only by a search about source pictures.
    """
    external = SqlExternalConditions(enabled_sources, build_enrichment_repos(session))
    return build_graph_repos(
        session,
        external=external,
        definitions=CollectionsDefinitions(build_collections_repos(session)),
    )

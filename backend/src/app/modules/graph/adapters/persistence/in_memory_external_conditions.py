import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from app.modules.graph.ports.collection_definitions import (
    CollectionDefinition,
    SmartCollection,
)

if TYPE_CHECKING:
    from app.modules.graph.ports.external_conditions import SqlPredicate, TypeSourcing
    from app.shared_kernel.content_filter import ContentFilter

READY = "attached"


@dataclass(frozen=True, kw_only=True)
class _Attachment:
    node_id: uuid.UUID
    owner_id: uuid.UUID
    content_type: str
    status: str
    field_key: str | None
    attribute_key: str | None


@dataclass(frozen=True, kw_only=True)
class _SourcePicture:
    node_id: uuid.UUID
    owner_id: uuid.UUID
    image: str | None
    provider: str


@dataclass(frozen=True, kw_only=True)
class _Collection:
    owner_id: uuid.UUID
    members: frozenset[uuid.UUID]
    definition: Mapping[str, Any] | None
    deleted: bool


class InMemoryExternalConditions:
    """Dict-backed `ExternalConditions` and `CollectionDefinitions` for tests.

    The SQL predicates are not available here; use the evaluator.
    """

    def __init__(self) -> None:
        self._attachments: list[_Attachment] = []
        self._source_pictures: list[_SourcePicture] = []
        self._enabled: frozenset[str] | None = None
        self._links: list[tuple[uuid.UUID, uuid.UUID, str]] = []
        self._type_sources: dict[str, frozenset[str]] = {}
        self._collections: dict[uuid.UUID, _Collection] = {}

    def add_attachment(
        self,
        node_id: uuid.UUID,
        *,
        owner_id: uuid.UUID,
        content_type: str = "image/png",
        status: str = READY,
        field_key: str | None = None,
        attribute_key: str | None = None,
    ) -> None:
        """Attach an asset owned by `owner_id` to an item, in a set if given."""
        self._attachments.append(
            _Attachment(
                node_id=node_id,
                owner_id=owner_id,
                content_type=content_type,
                status=status,
                field_key=field_key,
                attribute_key=attribute_key,
            )
        )

    def add_collection(
        self,
        collection_id: uuid.UUID,
        *,
        owner_id: uuid.UUID,
        members: Iterable[uuid.UUID] = (),
        definition: Mapping[str, Any] | None = None,
        deleted: bool = False,
    ) -> None:
        """Register a manual collection, or a smart one when given a definition."""
        self._collections[collection_id] = _Collection(
            owner_id=owner_id,
            members=frozenset(members),
            definition=definition,
            deleted=deleted,
        )

    def enable_sources(self, keys: Iterable[str]) -> None:
        """Say which sources are turned on; until then none is checked."""
        self._enabled = frozenset(keys)

    async def enabled_sources(self) -> frozenset[str] | None:
        """The sources that are turned on, if said."""
        return self._enabled

    def add_source_picture(
        self,
        node_id: uuid.UUID,
        *,
        owner_id: uuid.UUID,
        image: str | None,
        provider: str = "films",
    ) -> None:
        """Match an item to a source's record, which offers `image` (or none)."""
        self._source_pictures.append(
            _SourcePicture(
                node_id=node_id, owner_id=owner_id, image=image, provider=provider
            )
        )

    def add_source_link(
        self, node_id: uuid.UUID, *, owner_id: uuid.UUID, provider: str
    ) -> None:
        """Link an item to a source's record."""
        self._links.append((node_id, owner_id, provider))

    def use_sources(self, type_slug: str, providers: Iterable[str]) -> None:
        """Say which sources an item type uses, its parent's already settled."""
        self._type_sources[type_slug] = frozenset(providers)

    def source_link_predicate(
        self,
        mode: Literal["has", "none"],
        scope: ContentFilter,
        providers: frozenset[str] | None = None,
    ) -> SqlPredicate:
        """Not supported: the in-memory evaluator uses `source_link_matches`."""
        raise NotImplementedError

    def source_link_matches(
        self,
        node_id: uuid.UUID,
        mode: Literal["has", "none"],
        scope: ContentFilter,
        providers: frozenset[str] | None = None,
    ) -> bool:
        """Whether the caller has linked the item to a source (of `providers`)."""
        found = any(
            linked == node_id
            and scope.covers(owner)
            and (providers is None or provider in providers)
            for linked, owner, provider in self._links
        )
        return found == (mode == "has")

    async def sources_of_types(
        self, types: Sequence[TypeSourcing], scope: ContentFilter
    ) -> Mapping[str, frozenset[str]]:
        """The sources said with `use_sources`."""
        return {
            t.slug: self._type_sources[t.slug]
            for t in types
            if t.slug in self._type_sources
        }

    def source_picture_predicate(
        self,
        mode: Literal["has", "none"],
        scope: ContentFilter,
        providers: frozenset[str] | None = None,
    ) -> SqlPredicate:
        """Not supported: the in-memory evaluator uses `source_picture_matches`."""
        raise NotImplementedError

    def source_picture_matches(
        self,
        node_id: uuid.UUID,
        mode: Literal["has", "none"],
        scope: ContentFilter,
        providers: frozenset[str] | None = None,
    ) -> bool:
        """Whether a match of the caller's to a source offers the item a picture."""
        found = any(
            p.node_id == node_id
            and p.image
            and scope.covers(p.owner_id)
            and (providers is None or p.provider in providers)
            for p in self._source_pictures
        )
        return found == (mode == "has")

    def media_predicate(
        self,
        mode: Literal["has", "none"],
        type: Literal["image", "document"] | None,
        scope: ContentFilter,
        field: str | None = None,
        cover: bool | None = None,
    ) -> SqlPredicate:
        """Not supported: the in-memory evaluator uses `media_matches`."""
        raise NotImplementedError

    def media_matches(
        self,
        node_id: uuid.UUID,
        mode: Literal["has", "none"],
        type: Literal["image", "document"] | None,
        scope: ContentFilter,
        field: str | None = None,
        cover: bool | None = None,
    ) -> bool:
        """Whether the item has (or has none of) the caller's ready media."""
        found = any(
            a.node_id == node_id
            and a.status == READY
            and scope.covers(a.owner_id)
            and (field is None or a.field_key == field)
            and (cover is None or (a.attribute_key == "cover") == cover)
            and (
                type is None or a.content_type.startswith("image/") == (type == "image")
            )
            for a in self._attachments
        )
        return found == (mode == "has")

    def collection_predicate(
        self, collection_ids: Sequence[uuid.UUID] | None, scope: ContentFilter
    ) -> SqlPredicate:
        """Not supported: the in-memory evaluator uses `collection_matches`."""
        raise NotImplementedError

    def collection_matches(
        self,
        node_id: uuid.UUID,
        collection_ids: Sequence[uuid.UUID] | None,
        scope: ContentFilter,
    ) -> bool:
        """Whether the item is on any of these live manual collections in scope.

        With no list, any manual collection of the caller's.
        """
        chosen = (
            self._collections.values()
            if collection_ids is None
            else [
                found
                for collection_id in collection_ids
                if (found := self._collections.get(collection_id)) is not None
            ]
        )
        return any(
            not found.deleted
            and scope.covers(found.owner_id)
            and node_id in found.members
            for found in chosen
        )

    async def get(
        self, collection_id: uuid.UUID, scope: ContentFilter
    ) -> CollectionDefinition | None:
        """Return the live collection in `scope`, or None."""
        found = self._collections.get(collection_id)
        if found is None or found.deleted or not scope.covers(found.owner_id):
            return None
        return CollectionDefinition(definition=found.definition)

    async def list_smart(self, scope: ContentFilter) -> list[SmartCollection]:
        """Return every live smart collection in `scope`, ordered by id."""
        return [
            SmartCollection(id=collection_id, definition=found.definition)
            for collection_id, found in sorted(self._collections.items())
            if found.definition is not None
            and not found.deleted
            and scope.covers(found.owner_id)
        ]

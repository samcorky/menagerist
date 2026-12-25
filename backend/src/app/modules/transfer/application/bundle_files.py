"""Import and export bundle files: decode with a codec, then plan and apply."""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from app.modules.transfer.application.codecs import CodecRegistry  # noqa: TC001
from app.modules.transfer.application.extras import BundleExtras
from app.modules.transfer.application.permissions import TransferPermission
from app.modules.transfer.application.pipeline import (
    AppliedBundle,
    apply_bundle,
    plan_bundle,
)
from app.modules.transfer.domain.bundle import (
    BUNDLE_FORMAT,
    Bundle,
    preset_refs,
    unportable_condition,
)
from app.modules.transfer.domain.errors import InvalidBundleError
from app.modules.transfer.domain.plan import ClashPolicy, Plan
from app.shared_kernel.access import Access, Requires
from app.shared_kernel.cqrs import UseCase
from app.shared_kernel.location_precision import reduce_places
from app.shared_kernel.version import is_newer

if TYPE_CHECKING:
    from app.modules.transfer.domain.bundle import (
        BundleCollection,
        BundleConnection,
        BundleItem,
        BundleItemType,
        BundleRelationshipType,
    )
    from app.modules.transfer.ports.targets import (
        CollectionTarget,
        GraphTarget,
        PresetTarget,
    )
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

logger = structlog.get_logger()


@dataclass(kw_only=True)
class BundleFileRequest:
    """A parsed bundle file; its `format` field picks the codec that reads it."""

    data: Mapping[str, Any]


@dataclass(kw_only=True)
class ExportBundleQuery:
    """What to write to a file, and the format to write it in.

    The saved lists, fields and groups the types use are written too.
    """

    preset_ids: list[uuid.UUID] = field(default_factory=list)
    item_type_ids: list[uuid.UUID] = field(default_factory=list)
    relationship_type_ids: list[uuid.UUID] = field(default_factory=list)
    item_ids: list[uuid.UUID] = field(default_factory=list)
    # A condition tree, as the item search takes it: every item it matches.
    item_query: Mapping[str, Any] | None = None
    collection_ids: list[uuid.UUID] = field(default_factory=list)
    # Collections written as what they hold now: a smart one becomes a manual list.
    snapshot_collection_ids: list[uuid.UUID] = field(default_factory=list)
    format: str = BUNDLE_FORMAT


class _FileUseCase:
    def __init__(
        self,
        guard: AccessGuard,
        codecs: CodecRegistry,
        presets: PresetTarget,
        graph: GraphTarget,
        collections: CollectionTarget,
        app_version: str,
    ) -> None:
        """Initialise with the access guard, the codecs, the targets and our version."""
        self._guard = guard
        self._codecs = codecs
        self._presets = presets
        self._graph = graph
        self._collections = collections
        self._app_version = app_version

    def _decode(self, request: BundleFileRequest) -> Bundle:
        return self._codecs.get(request.data.get("format")).decode(request.data)


class PlanBundleImport(_FileUseCase, UseCase[BundleFileRequest, Plan]):
    """Return the plan `ImportBundle` would apply to a file; nothing is written.

    A taken type name is skipped, as importing keeps what the person has.

    Raises:
        UnknownFormatError: no codec reads the file's format.
        ValidationError: the file, or something in it, is not valid.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_IMPORT)

    async def _handle(self, request: BundleFileRequest, actor: Actor) -> Plan:
        """Decode the file and plan it against what the person has."""
        bundle = self._decode(request)
        plan = await plan_bundle(
            bundle,
            self._presets,
            self._graph,
            clash=ClashPolicy.SKIP,
            extras=BundleExtras(collections=self._collections),
        )
        return replace(
            plan,
            made_by_newer_version=is_newer(bundle.app_version, self._app_version),
        )


class ImportBundle(_FileUseCase, UseCase[BundleFileRequest, AppliedBundle]):
    """Import a file: plan it as `PlanBundleImport` does, then apply that plan.

    Raises:
        UnknownFormatError: no codec reads the file's format.
        ValidationError: the file, or something in it, is not valid.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_IMPORT)

    async def _handle(self, request: BundleFileRequest, actor: Actor) -> AppliedBundle:
        """Decode, plan and apply the file."""
        bundle = self._decode(request)
        extras = BundleExtras(collections=self._collections)
        plan = await plan_bundle(
            bundle, self._presets, self._graph, clash=ClashPolicy.SKIP, extras=extras
        )
        applied = await apply_bundle(
            plan, bundle, self._presets, self._graph, extras=extras
        )
        logger.info(
            "bundle imported",
            created=applied.total_created,
            skipped=applied.total_skipped,
        )
        return applied


@dataclass(kw_only=True, frozen=True)
class GatheredBundle:
    """What an export holds, and whether any place in it was made less precise."""

    bundle: Bundle
    rounds_places: bool


class BundleExporter(_FileUseCase):
    """Gathers what an export was asked for, for a use case that writes it."""

    async def _snapshot(self, collection: BundleCollection) -> BundleCollection:
        """A smart collection as a manual one holding what it matches now.

        Its chosen totals stay; its conditions do not, so they need not travel.
        """
        if collection.definition is None:
            return collection
        found = await self._graph.find_item_ids(collection.definition)
        return replace(
            collection,
            definition=None,
            item_refs=tuple(str(item_id) for item_id in found),
        )

    async def _gather(self, request: ExportBundleQuery) -> GatheredBundle:
        """Read the types, then the presets they use and those asked for."""
        codec = self._codecs.get(request.format)
        if not (
            request.preset_ids
            or request.item_type_ids
            or request.relationship_type_ids
            or request.item_ids
            or request.item_query is not None
            or request.collection_ids
            or request.snapshot_collection_ids
        ):
            raise InvalidBundleError("Choose something to export.")
        if set(request.collection_ids) & set(request.snapshot_collection_ids):
            raise InvalidBundleError(
                "A collection goes as it is or as a snapshot, not both."
            )
        collections = await self._collections.read_collections(
            list(dict.fromkeys(request.collection_ids))
        )
        _refuse_unportable(collections)
        collections += [
            await self._snapshot(c)
            for c in await self._collections.read_collections(
                list(dict.fromkeys(request.snapshot_collection_ids))
            )
        ]
        # A manual collection brings its items, so the file stands alone.
        matched = (
            []
            if request.item_query is None
            else await self._graph.find_item_ids(request.item_query)
        )
        item_ids = _with_ids(
            [*request.item_ids, *matched],
            (ref for c in collections for ref in c.item_refs),
        )
        items = await self._graph.read_items(item_ids)
        connections = await self._graph.read_connections(item_ids)
        # Items and connections bring the types they use, so the file stands alone.
        item_types = await self._graph.read_item_types(
            _with_ids(request.item_type_ids, (i.type_ref for i in items))
        )
        relationship_types = await self._graph.read_relationship_types(
            _with_ids(request.relationship_type_ids, (c.type_ref for c in connections))
        )
        wanted = {str(i): i for i in request.preset_ids}
        schemas = [t.attributes_schema for t in item_types]
        schemas += [r.attributes_schema for r in relationship_types]
        for schema in schemas:
            for ref in sorted(preset_refs(schema)):
                wanted.setdefault(ref, uuid.UUID(ref))
        presets = await self._presets.read(list(wanted.values()))
        # A file leaves the app, so each place goes as precisely as its field says.
        exact = _attributes(items, connections)
        items = _reduced_items(items, item_types)
        connections = _reduced_connections(connections, relationship_types)
        bundle = Bundle(
            id=codec.format,
            item_limit=len(items),
            connection_limit=len(connections),
            presets=tuple(presets),
            relationship_types=tuple(relationship_types),
            item_types=tuple(item_types),
            items=tuple(items),
            connections=tuple(connections),
            collections=tuple(collections),
            exported_at=datetime.now(UTC).replace(microsecond=0),
            app_version=self._app_version,
        )
        return GatheredBundle(
            bundle=bundle,
            rounds_places=exact != _attributes(items, connections),
        )


class ExportBundle(BundleExporter, UseCase[ExportBundleQuery, dict[str, Any]]):
    """Write the person's presets, types, items and collections given as a file.

    A type's saved lists come with it, so the file can be imported on its own.

    Raises:
        UnknownFormatError: no codec writes the format asked for.
        InvalidBundleError: there is nothing to export.
        NotFoundError: an id is not one of the person's own.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_READ)

    async def _handle(self, request: ExportBundleQuery, actor: Actor) -> dict[str, Any]:
        """Gather it and encode it."""
        return self._codecs.get(request.format).encode(
            (await self._gather(request)).bundle
        )


def _attributes(
    items: Iterable[BundleItem], connections: Iterable[BundleConnection]
) -> list[Mapping[str, Any]]:
    """Every value the export holds, to compare before and after rounding."""
    return [i.attributes for i in items] + [c.attributes for c in connections]


def _reduced_items(
    items: Iterable[BundleItem], types: Iterable[BundleItemType]
) -> list[BundleItem]:
    """The items with their places reduced by their type's fields and their own."""
    schemas = {t.ref: t.attributes_schema for t in types}
    return [
        replace(
            item,
            attributes=reduce_places(
                reduce_places(item.attributes, schemas.get(item.type_ref or "")),
                item.extra_schema,
            ),
        )
        for item in items
    ]


def _reduced_connections(
    connections: Iterable[BundleConnection],
    types: Iterable[BundleRelationshipType],
) -> list[BundleConnection]:
    """The connections with their places reduced by their type's fields."""
    schemas = {t.ref: t.attributes_schema for t in types}
    return [
        replace(
            connection,
            attributes=reduce_places(
                connection.attributes, schemas.get(connection.type_ref)
            ),
        )
        for connection in connections
    ]


def _unportable_reason(path: str, reason: str) -> str:
    """Why a condition cannot go in a file, in words a person can act on."""
    return f"its condition at '{path}' is not portable ({reason})"


def _refuse_unportable(collections: Iterable[BundleCollection]) -> None:
    """Refuse a smart collection that would behave differently once imported."""
    for collection in collections:
        if collection.definition is None:
            continue
        found = unportable_condition(collection.definition)
        if found is not None:
            path, reason = found
            raise InvalidBundleError(
                f"Collection '{collection.name}' cannot be exported as it is: "
                + f"{_unportable_reason(path, reason)}. Export a snapshot of what "
                + "it holds now instead."
            )


def _with_ids(asked: list[uuid.UUID], refs: Iterable[str | None]) -> list[uuid.UUID]:
    """The ids asked for, then those of `refs` not already there; refs are ids."""
    ids = dict.fromkeys(asked)
    ids.update(dict.fromkeys(uuid.UUID(r) for r in refs if r is not None))
    return list(ids)


@dataclass(kw_only=True)
class CollectionExportOptionsQuery:
    """The collection to say how it can be exported."""

    collection_id: uuid.UUID


@dataclass(kw_only=True, frozen=True)
class CollectionExportOptions:
    """How a collection can go into a file.

    `smart` collections offer a choice; a manual one has one way. A smart collection
    whose conditions cannot travel gives the reason in `definition_problem`, and only
    a snapshot is open to it.
    """

    smart: bool
    definition_problem: str | None = None


class GetCollectionExportOptions(
    _FileUseCase, UseCase[CollectionExportOptionsQuery, CollectionExportOptions]
):
    """Say whether a collection's conditions can go in a file, and why not.

    Raises:
        NotFoundError: the collection is not one of the person's own.
    """

    access: ClassVar[Access] = Requires(TransferPermission.BUNDLE_READ)

    async def _handle(
        self, request: CollectionExportOptionsQuery, actor: Actor
    ) -> CollectionExportOptions:
        """Read the collection and check its conditions as an export would."""
        [collection] = await self._collections.read_collections([request.collection_id])
        if collection.definition is None:
            return CollectionExportOptions(smart=False)
        found = unportable_condition(collection.definition)
        if found is None:
            return CollectionExportOptions(smart=True)
        return CollectionExportOptions(smart=True, definition_problem=found[1])

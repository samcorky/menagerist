"""Every route to content is scoped: ports, implementations, use cases and models.

A new content method without a `scope`, a new content use case without a
`Content` stance, or a new owned model without `OwnedMixin` fails here, so none
can ship silently unscoped.
"""

import annotationlib
import importlib
import inspect
import pkgutil
from typing import Any

import pytest

from app.entrypoints.api.shared.bridges.collection_connections import (
    GraphConnectionLookup,
)
from app.entrypoints.api.shared.bridges.collection_items import GraphItemLookup
from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_collection_repository import (  # noqa: E501
    InMemoryCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_connection_lookup import (
    InMemoryConnectionLookup,
)
from app.modules.collections.adapters.persistence.in_memory_item_lookup import (
    InMemoryItemLookup,
)
from app.modules.collections.adapters.persistence.in_memory_membership_repository import (  # noqa: E501
    InMemoryMembershipRepository,
)
from app.modules.collections.adapters.persistence.membership_repository import (
    SqlAlchemyMembershipRepository,
)
from app.modules.collections.adapters.persistence.models import CollectionModel
from app.modules.collections.ports.collection_repository import CollectionRepository
from app.modules.collections.ports.connection_lookup import ConnectionLookup
from app.modules.collections.ports.item_lookup import ItemLookup
from app.modules.collections.ports.membership_repository import MembershipRepository
from app.modules.graph.adapters.persistence.edge_repository import (
    SqlAlchemyEdgeRepository,
)
from app.modules.graph.adapters.persistence.edge_type_repository import (
    SqlAlchemyEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.history_repository import (
    SqlAlchemyHistoryRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_history_repository import (
    InMemoryHistoryRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.adapters.persistence.models import (
    EdgeModel,
    EdgePointModel,
    HistoryEntryModel,
    NodeModel,
    NodePointModel,
)
from app.modules.graph.adapters.persistence.node_repository import (
    SqlAlchemyNodeRepository,
)
from app.modules.graph.adapters.persistence.node_type_repository import (
    SqlAlchemyNodeTypeRepository,
)
from app.modules.graph.ports.edge_repository import EdgeRepository
from app.modules.graph.ports.edge_type_repository import EdgeTypeRepository
from app.modules.graph.ports.history_repository import HistoryRepository
from app.modules.graph.ports.node_repository import NodeRepository
from app.modules.graph.ports.node_type_repository import NodeTypeRepository
from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (
    InMemoryMediaAssetRepository,
)
from app.modules.media.adapters.persistence.in_memory_media_attachment_repository import (  # noqa: E501
    InMemoryMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.media_asset_repository import (
    SqlAlchemyMediaAssetRepository,
)
from app.modules.media.adapters.persistence.media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.models import MediaAssetModel
from app.modules.media.ports.media_asset_repository import MediaAssetRepository
from app.modules.media.ports.media_attachment_repository import (
    MediaAttachmentRepository,
)
from app.modules.memory.adapters.persistence.models import MemoryEntryModel
from app.modules.presets.adapters.persistence.in_memory_preset_repository import (
    InMemoryPresetRepository,
)
from app.modules.presets.adapters.persistence.models import PresetModel
from app.modules.presets.adapters.persistence.preset_repository import (
    SqlAlchemyPresetRepository,
)
from app.modules.presets.ports.preset_repository import PresetRepository
from app.modules.settings.adapters.persistence.models import SettingValueModel
from app.modules.transfer.adapters.persistence.in_memory_run_repository import (
    InMemoryRunRepository,
)
from app.modules.transfer.adapters.persistence.models import RunModel, SavedMappingModel
from app.modules.transfer.adapters.persistence.run_repository import (
    SqlAlchemyRunRepository,
)
from app.modules.transfer.ports.run_repository import RunRepository
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.adapters.persistence.models import ViewModel
from app.modules.views.adapters.persistence.view_repository import (
    SqlAlchemyViewRepository,
)
from app.modules.views.ports.view_repository import ViewRepository
from app.platform.database import Base
from app.platform.orm_mixins import OwnedMixin
from app.shared_kernel.access import Content, Requires
from app.shared_kernel.cqrs import UseCase

# Port methods that take no scope, per port, and why. Anything else must take
# `scope`; an entry naming a method the port no longer has fails as stale.
_CLAIM = "system job that assigns owners to ownerless rows; reads no content"
_ADD = "persists a new entity; the use case stamps the owner"
_SAVE = "persists an entity already fetched through a scoped read"
_RETENTION = "system-only retention purge reads every owner's rows by age"
_PURGE = "system-only hard delete by id; the System use case reads no content"
_PURGE_IDS = "names the ids a purge is about to delete, of an item already checked"
NO_SCOPE_NEEDED: dict[type, dict[str, str]] = {
    NodeRepository: {
        "add": _ADD,
        "save": _SAVE,
        "claim_orphaned": _CLAIM,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
        "count_deleted_before": _RETENTION,
    },
    NodeTypeRepository: {
        "add": _ADD,
        "save": _SAVE,
        "claim_orphaned": _CLAIM,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
    },
    EdgeTypeRepository: {
        "add": _ADD,
        "save": _SAVE,
        "claim_orphaned": _CLAIM,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
    },
    EdgeRepository: {
        "add": _ADD,
        "save": _SAVE,
        "claim_orphaned": _CLAIM,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
        "count_deleted_before": _RETENTION,
        "purge_for_node": _PURGE,
        "ids_for_node": _PURGE_IDS,
    },
    CollectionRepository: {
        "add": _ADD,
        "save": _SAVE,
        "claim_orphaned": _CLAIM,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
        "count_deleted_before": _RETENTION,
    },
    MembershipRepository: {
        "purge_for_collection": _PURGE,
        "purge_for_item": _PURGE,
        "add": "links ids the use case already checked in scope",
        "remove": "unlinks ids the use case already checked in scope",
    },
    ItemLookup: {},
    ConnectionLookup: {},
    HistoryRepository: {
        "add": "appends the entry for a change the use case has already checked",
        "purge_for_item": _PURGE,
        "purge_for_subject": _PURGE,
    },
    MediaAssetRepository: {
        "add": _ADD,
        "save": _SAVE,
        "delete": "removes an asset the use case already fetched through a scope",
        "claim_orphaned": _CLAIM,
        "existing_ids": "system-only existence check by id for the stray-file sweep",
        "source_providers": "system-only: which sources have kept files, for credits",
    },
    MediaAttachmentRepository: {
        "lock_target": "takes a lock and returns nothing",
        "add": "persists an attachment after the asset and target were checked",
        "update": "persists an attachment fetched through its asset's scope",
        "delete": "removes an attachment fetched through its asset's scope",
    },
    RunRepository: {"add": _ADD, "save": _SAVE, "claim_orphaned": _CLAIM},
    ViewRepository: {
        "add": _ADD,
        "save": _SAVE,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
        "count_deleted_before": _RETENTION,
    },
    PresetRepository: {
        "add": _ADD,
        "save": _SAVE,
        "claim_orphaned": _CLAIM,
        "purge": _PURGE,
        "list_deleted_before": _RETENTION,
    },
}

# Each port with its in-memory twin and its SQL (or bridge) implementation.
PORTS: list[tuple[type, tuple[type, ...]]] = [
    (NodeRepository, (InMemoryNodeRepository, SqlAlchemyNodeRepository)),
    (EdgeRepository, (InMemoryEdgeRepository, SqlAlchemyEdgeRepository)),
    (NodeTypeRepository, (InMemoryNodeTypeRepository, SqlAlchemyNodeTypeRepository)),
    (EdgeTypeRepository, (InMemoryEdgeTypeRepository, SqlAlchemyEdgeTypeRepository)),
    (
        CollectionRepository,
        (InMemoryCollectionRepository, SqlAlchemyCollectionRepository),
    ),
    (
        MembershipRepository,
        (InMemoryMembershipRepository, SqlAlchemyMembershipRepository),
    ),
    (ItemLookup, (InMemoryItemLookup, GraphItemLookup)),
    (ConnectionLookup, (InMemoryConnectionLookup, GraphConnectionLookup)),
    (HistoryRepository, (InMemoryHistoryRepository, SqlAlchemyHistoryRepository)),
    (
        MediaAssetRepository,
        (InMemoryMediaAssetRepository, SqlAlchemyMediaAssetRepository),
    ),
    (
        MediaAttachmentRepository,
        (InMemoryMediaAttachmentRepository, SqlAlchemyMediaAttachmentRepository),
    ),
    (
        RunRepository,
        (InMemoryRunRepository, SqlAlchemyRunRepository),
    ),
    (PresetRepository, (InMemoryPresetRepository, SqlAlchemyPresetRepository)),
    (ViewRepository, (InMemoryViewRepository, SqlAlchemyViewRepository)),
]
IMPLEMENTATIONS = [(port, impl) for port, impls in PORTS for impl in impls]


def _public_methods(cls: type) -> dict[str, Any]:
    return {
        name: member
        for name, member in inspect.getmembers(cls, inspect.isfunction)
        if not name.startswith("_")
    }


def _signature(function: Any) -> inspect.Signature:  # noqa: ANN401
    """The signature with annotations as text (some live under TYPE_CHECKING)."""
    return inspect.signature(function, annotation_format=annotationlib.Format.STRING)


def _has_content_filter(function: Any) -> bool:  # noqa: ANN401
    parameter = _signature(function).parameters.get("scope")
    return parameter is not None and parameter.annotation == "ContentFilter"


@pytest.mark.parametrize("port", [p for p, _ in PORTS], ids=lambda p: p.__name__)
def test_every_port_method_takes_a_content_filter(port: type) -> None:
    """A port method that is not a known no-content write takes a `ContentFilter`."""
    missing = [
        name
        for name, method in _public_methods(port).items()
        if name not in NO_SCOPE_NEEDED[port] and not _has_content_filter(method)
    ]
    assert missing == [], f"{port.__name__} methods without scope: ContentFilter"


@pytest.mark.parametrize("port", [p for p, _ in PORTS], ids=lambda p: p.__name__)
def test_scope_exemptions_are_current(port: type) -> None:
    """An exemption must name a real method that does not take a scope."""
    methods = _public_methods(port)
    stale = set(NO_SCOPE_NEEDED[port]) - set(methods)
    assert stale == set()
    scoped = [
        name
        for name in NO_SCOPE_NEEDED[port]
        if "scope" in _signature(methods[name]).parameters
    ]
    assert scoped == [], f"{port.__name__} exempts methods that already take scope"


@pytest.mark.parametrize(
    ("port", "implementation"), IMPLEMENTATIONS, ids=lambda c: c.__name__
)
def test_implementations_mirror_the_port_scope(
    port: type, implementation: type
) -> None:
    """The in-memory and SQL implementations match the port's parameters exactly."""
    methods = _public_methods(implementation)
    drift = []
    for name, port_method in _public_methods(port).items():
        impl_method = methods.get(name)
        if impl_method is None:
            drift.append(f"{name}: not implemented")
            continue
        want = [(p.name, p.kind) for p in _signature(port_method).parameters.values()]
        got = [(p.name, p.kind) for p in _signature(impl_method).parameters.values()]
        if want != got:
            drift.append(f"{name}: parameters {got} != port {want}")
        if name not in NO_SCOPE_NEEDED[port] and not _has_content_filter(impl_method):
            drift.append(f"{name}: scope is not annotated ContentFilter")
    assert drift == [], f"{implementation.__name__} drifts from {port.__name__}"


# Use cases that carry no per-person content, and why. Every other use case in
# the content modules must declare a `Content` or `Requires` stance.
UNSCOPED_USE_CASES = {
    # System-actor jobs run once by the first-admin claim: assign owners only.
    "ClaimOrphanedItems": "first-admin claim",
    "ClaimOrphanedTypes": "first-admin claim",
    "ClaimLegacyCollections": "first-admin claim",
    "ClaimOrphanedMedia": "first-admin claim",
    "ClaimOrphanedInstallations": "first-admin claim",
    "ClaimOrphanedPresets": "first-admin claim",
    # System-actor maintenance jobs, run from the media CLI: they sweep all content.
    "CleanupExpiredMedia": "system maintenance job",
    "RemoveStrayMediaFiles": "system maintenance job",
    "RegenerateThumbnails": "system maintenance job",
    "BackfillMediaPositions": "system maintenance job",
    # System-actor hard deletes run by example-pack removal, by id.
    "PurgeNode": "system purge",
    "PurgeEdge": "system purge",
    "PurgeCollection": "system purge",
    # System-actor retention purge, run from the data CLI: sweeps all owners by age.
    "PurgeExpiredNodes": "system retention purge",
    "PurgeExpiredCollections": "system retention purge",
    "PurgeExpiredTypes": "system retention purge of types, which hold no item content",
    "PurgeExpiredPresets": "system retention purge of presets",
    "PurgeExpiredViews": "system retention purge of saved views",
    "PurgeItemMemberships": "system purge",
    "PurgeAttachment": "system purge",
}
SAFE_STANCES = (Content, Requires)
CONTENT_MODULES = ("graph", "collections", "media", "examples", "presets", "views")


def _use_cases() -> dict[str, type]:
    found: dict[str, type] = {}
    for module in CONTENT_MODULES:
        package = importlib.import_module(f"app.modules.{module}.application")
        for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
            loaded = importlib.import_module(info.name)
            for name, cls in inspect.getmembers(loaded, inspect.isclass):
                if (
                    cls.__module__ == loaded.__name__
                    and issubclass(cls, UseCase)
                    and not inspect.isabstract(cls)
                ):
                    found[name] = cls
    return found


def _is_safe(cls: type) -> bool:
    """Whether the use case is scoped to its owner or gated by a permission."""
    return isinstance(getattr(cls, "access", None), SAFE_STANCES)


def test_every_content_use_case_is_scoped_or_excluded() -> None:
    """A use case with no `Content` or `Requires` stance and not excluded fails."""
    unscoped = sorted(
        name
        for name, cls in _use_cases().items()
        if not _is_safe(cls) and name not in UNSCOPED_USE_CASES
    )
    assert unscoped == [], "declare access = Content() or Requires(...)"


def test_exclusions_are_current() -> None:
    """An excluded use case must exist and must not already be scoped."""
    cases = _use_cases()
    stale = sorted(
        name
        for name in UNSCOPED_USE_CASES
        if name not in cases or _is_safe(cases[name])
    )
    assert stale == []


# Content models carry the owner column through the shared mixin.
OWNED_MODELS = (
    NodeModel,
    EdgeModel,
    HistoryEntryModel,
    MediaAssetModel,
    RunModel,
    PresetModel,
)
# Their `owner_id` is NOT NULL (every collection, saved view and saved mapping has
# an owner from the start), so they declare their own column instead of the
# nullable mixin.
OWNER_COLUMN_WITHOUT_MIXIN = (CollectionModel, ViewModel, SavedMappingModel)
# Derived from an item or a connection and only ever used to pick among those the query
# has already scoped; its repository writes their own owner.
OWNER_COPIED_FROM_ITEM = (NodePointModel, EdgePointModel)
# A setting value is not content: its `owner_id` is part of the row's address (NULL
# means instance-wide) and the repository always filters on scope, owner and key.
# A remembered entry is the same: its owner, list and key are its address, and the
# repository only ever reads and writes by owner.
OWNER_IN_ADDRESS_NOT_CONTENT = (SettingValueModel, MemoryEntryModel)


@pytest.mark.parametrize("model", OWNED_MODELS, ids=lambda m: m.__name__)
def test_content_models_carry_the_owned_mixin(model: type) -> None:
    """Content rows have an owner column through `OwnedMixin`."""
    assert issubclass(model, OwnedMixin)


def test_every_model_with_an_owner_column_is_known() -> None:
    """A new model with `owner_id` must use the mixin or be listed here."""
    unknown = sorted(
        mapper.class_.__name__
        for mapper in Base.registry.mappers
        if "owner_id" in mapper.columns
        and not issubclass(mapper.class_, OwnedMixin)
        and mapper.class_ not in OWNER_COLUMN_WITHOUT_MIXIN
        and mapper.class_ not in OWNER_IN_ADDRESS_NOT_CONTENT
        and mapper.class_ not in OWNER_COPIED_FROM_ITEM
    )
    assert unknown == []

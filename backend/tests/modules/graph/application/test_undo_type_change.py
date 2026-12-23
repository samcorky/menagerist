"""Putting back changes to item types and connection types (#1328)."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.create_edge_type import (
    CreateEdgeType,
    CreateEdgeTypeCommand,
)
from app.modules.graph.application.create_node_type import (
    CreateNodeType,
    CreateNodeTypeCommand,
)
from app.modules.graph.application.delete_node_type import (
    DeleteNodeType,
    DeleteNodeTypeCommand,
)
from app.modules.graph.application.list_type_history import (
    ListTypeHistory,
    ListTypeHistoryQuery,
)
from app.modules.graph.application.undo_type_change import (
    UndoTypeChange,
    UndoTypeChangeCommand,
)
from app.modules.graph.application.update_edge_type import (
    UpdateEdgeType,
    UpdateEdgeTypeCommand,
)
from app.modules.graph.application.update_node_type import (
    UpdateNodeType,
    UpdateNodeTypeCommand,
)
from app.modules.graph.domain.errors import (
    EdgeTypeNotFoundError,
    HistoryEntryNotFoundError,
    NodeTypeNotFoundError,
    NotUndoableError,
)
from app.modules.graph.domain.history import ChangeCause, HistoryEntry, SubjectKind
from app.modules.graph.domain.type_settings import TypeSettings
from app.modules.graph.domain.undo import SkipReason
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ConflictError, ValidationError

if TYPE_CHECKING:
    from app.modules.graph.application.undo_item_change import UndoOutcome

PERSON = Actor(id=uuid.UUID(int=7), roles=frozenset({"admin"}))
GUARD = InMemoryAccessGuard()
NODE = SubjectKind.NODE_TYPE
EDGE = SubjectKind.EDGE_TYPE


class World:
    """One in-memory graph and the use cases that change and undo types."""

    def __init__(self) -> None:
        self.repos = build_in_memory_graph_repos()
        self.uow = create_in_memory_graph_uow(self.repos)
        self.update_node = UpdateNodeType(self.uow, GUARD)
        self.update_edge = UpdateEdgeType(self.uow, GUARD)
        self.undo = UndoTypeChange(self.uow, GUARD, self.update_node, self.update_edge)

    async def node_type(self, **kwargs: Any) -> uuid.UUID:  # noqa: ANN401
        """Create an item type."""
        made = await CreateNodeType(self.uow, GUARD).handle(
            CreateNodeTypeCommand(slug="film", label="Film", **kwargs), PERSON
        )
        return made.id

    async def edge_type(self, **kwargs: Any) -> uuid.UUID:  # noqa: ANN401
        """Create a connection type."""
        made = await CreateEdgeType(self.uow, GUARD).handle(
            CreateEdgeTypeCommand(slug="owns", label="Owns", **kwargs), PERSON
        )
        return made.id

    async def newest(self, kind: SubjectKind, type_id: uuid.UUID) -> HistoryEntry:
        """The newest entry about the type."""
        page = await ListTypeHistory(self.repos, GUARD).handle(
            ListTypeHistoryQuery(subject_kind=kind, type_id=type_id, limit=5), PERSON
        )
        return page.items[0]

    async def undo_newest(
        self,
        kind: SubjectKind,
        type_id: uuid.UUID,
        fields: tuple[str, ...] | None = None,
    ) -> tuple[HistoryEntry, UndoOutcome]:
        """Undo the newest entry; return it and the outcome."""
        entry = await self.newest(kind, type_id)
        outcome = await self.undo.handle(
            UndoTypeChangeCommand(
                subject_kind=kind, type_id=type_id, entry_id=entry.id, fields=fields
            ),
            PERSON,
        )
        return entry, outcome


@pytest.fixture
def world() -> World:
    """A fresh world."""
    return World()


async def test_an_item_types_wording_and_look_are_put_back(world: World) -> None:
    """Label, description, icon and colour go back, recorded as an undo."""
    type_id = await world.node_type(description="Old", icon="film", colour="teal")
    await world.update_node.handle(
        UpdateNodeTypeCommand(
            node_type_id=type_id,
            label="Movie",
            description="New",
            icon="clapperboard",
            colour="pink",
        ),
        PERSON,
    )

    entry, outcome = await world.undo_newest(NODE, type_id)

    assert set(outcome.restored) == {"label", "description", "icon", "colour"}
    stored = await world.repos.node_types.get(type_id, scope=ContentFilter.everyone())
    assert stored is not None
    assert (stored.label, stored.description, stored.icon, stored.colour) == (
        "Film",
        "Old",
        "film",
        "teal",
    )
    undone = await world.newest(NODE, type_id)
    assert (undone.cause, undone.undoes) == (ChangeCause.UNDO, entry.id)


async def test_an_icon_and_colour_that_were_added_are_taken_away(world: World) -> None:
    """A value with no old one is removed again."""
    type_id = await world.node_type()
    await world.update_node.handle(
        UpdateNodeTypeCommand(
            node_type_id=type_id, icon="film", colour="teal", description="Words"
        ),
        PERSON,
    )

    _, outcome = await world.undo_newest(NODE, type_id)

    assert set(outcome.restored) == {"icon", "colour", "description"}
    stored = await world.repos.node_types.get(type_id, scope=ContentFilter.everyone())
    assert stored is not None
    assert (stored.icon, stored.colour, stored.description) == (None, None, "")


async def test_settings_and_fields_are_put_back(world: World) -> None:
    """Each setting and field goes back on its own, as does the required list."""
    schema = {
        "type": "object",
        "properties": {"year": {"type": "integer"}},
        "required": ["year"],
    }
    type_id = await world.node_type(
        attributes_schema=schema, settings=TypeSettings(card_fit="fit")
    )
    changed = {
        "type": "object",
        "properties": {"year": {"type": "string"}, "rating": {"type": "string"}},
    }
    await world.update_node.handle(
        UpdateNodeTypeCommand(
            node_type_id=type_id,
            attributes_schema=changed,
            settings=TypeSettings(card_fit="fill", connections_first=True),
        ),
        PERSON,
    )

    _, outcome = await world.undo_newest(NODE, type_id)

    assert set(outcome.restored) == {
        "fields.year",
        "fields.rating",
        "required",
        "settings.card_fit",
        "settings.connections_first",
    }
    stored = await world.repos.node_types.get(type_id, scope=ContentFilter.everyone())
    assert stored is not None
    assert stored.attributes_schema == schema
    assert stored.settings == TypeSettings(card_fit="fit")


async def test_a_field_changed_since_is_left(world: World) -> None:
    """Only what still holds the entry's value is put back."""
    type_id = await world.node_type(description="Old")
    update = world.update_node
    await update.handle(
        UpdateNodeTypeCommand(node_type_id=type_id, description="New", label="Movie"),
        PERSON,
    )
    entry = await world.newest(NODE, type_id)
    await update.handle(
        UpdateNodeTypeCommand(node_type_id=type_id, description="Newer"), PERSON
    )

    outcome = await world.undo.handle(
        UndoTypeChangeCommand(subject_kind=NODE, type_id=type_id, entry_id=entry.id),
        PERSON,
    )

    assert outcome.restored == ("label",)
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("description", SkipReason.CHANGED_SINCE)
    ]


async def test_a_parent_change_is_not_undoable_here(world: World) -> None:
    """A move between parents has rules of its own."""
    parent = await world.node_type()
    child = (
        await CreateNodeType(world.uow, GUARD).handle(
            CreateNodeTypeCommand(slug="short", label="Short"), PERSON
        )
    ).id
    await world.update_node.handle(
        UpdateNodeTypeCommand(node_type_id=child, parent="film", label="Shorts"), PERSON
    )

    _, outcome = await world.undo_newest(NODE, child)

    assert outcome.restored == ("label",)
    assert [(s.field, s.reason) for s in outcome.skipped] == [
        ("parent", SkipReason.NOT_UNDOABLE)
    ]
    assert parent


async def test_a_connection_types_details_are_put_back(world: World) -> None:
    """Wording, direction, limits and fields go back."""
    schema = {"type": "object", "properties": {"since": {"type": "integer"}}}
    type_id = await world.edge_type(
        reverse_label="Owned by",
        description="Old",
        source_types=("film",),
        attributes_schema=schema,
    )
    await world.update_edge.handle(
        UpdateEdgeTypeCommand(
            edge_type_id=type_id,
            label="Has",
            reverse_label="Had by",
            description="New",
            directional=False,
            source_types=(),
            target_types=("film",),
            attributes_schema={"type": "object", "properties": {}},
        ),
        PERSON,
    )

    entry, outcome = await world.undo_newest(EDGE, type_id)

    assert set(outcome.restored) >= {
        "label",
        "reverse_label",
        "description",
        "directional",
        "source_types",
        "target_types",
        "fields.since",
    }
    stored = await world.repos.edge_types.get(type_id, scope=ContentFilter.everyone())
    assert stored is not None
    assert (stored.label, stored.reverse_label, stored.description) == (
        "Owns",
        "Owned by",
        "Old",
    )
    assert stored.directional is True
    assert stored.source_types == ("film",)
    assert stored.target_types == ()
    assert stored.attributes_schema == schema
    assert (await world.newest(EDGE, type_id)).undoes == entry.id


async def test_a_holder_and_a_removed_reverse_label_are_put_back(world: World) -> None:
    """A holder goes back, and a reverse label that was added is taken away."""
    type_id = await world.edge_type()
    await world.update_edge.handle(
        UpdateEdgeTypeCommand(
            edge_type_id=type_id, holder="source", reverse_label="Owned by"
        ),
        PERSON,
    )

    _, outcome = await world.undo_newest(EDGE, type_id)

    assert set(outcome.restored) == {"holder", "reverse_label"}
    stored = await world.repos.edge_types.get(type_id, scope=ContentFilter.everyone())
    assert stored is not None
    assert (stored.holder, stored.reverse_label) == ("none", "")


async def test_a_creation_is_not_undoable(world: World) -> None:
    """Only a change to a type's own fields can be put back."""
    type_id = await world.node_type()
    entry = await world.newest(NODE, type_id)

    with pytest.raises(NotUndoableError):
        await world.undo.handle(
            UndoTypeChangeCommand(
                subject_kind=NODE, type_id=type_id, entry_id=entry.id
            ),
            PERSON,
        )


async def test_an_entry_of_another_type_or_none_is_not_found(world: World) -> None:
    """The entry must be about this type."""
    first = await world.node_type()
    second = (
        await CreateNodeType(world.uow, GUARD).handle(
            CreateNodeTypeCommand(slug="show", label="Show"), PERSON
        )
    ).id
    entry = await world.newest(NODE, first)

    for entry_id, type_id in ((entry.id, second), (uuid.uuid7(), first)):
        with pytest.raises(HistoryEntryNotFoundError):
            await world.undo.handle(
                UndoTypeChangeCommand(
                    subject_kind=NODE, type_id=type_id, entry_id=entry_id
                ),
                PERSON,
            )


async def test_a_type_that_is_gone_is_not_found(world: World) -> None:
    """A deleted type cannot be changed, so its entries cannot be undone."""
    type_id = await world.node_type()
    await world.update_node.handle(
        UpdateNodeTypeCommand(node_type_id=type_id, label="Movie"), PERSON
    )
    entry = await world.newest(NODE, type_id)
    await DeleteNodeType(world.uow, GUARD).handle(
        DeleteNodeTypeCommand(node_type_id=type_id), PERSON
    )
    edge_id = await world.edge_type()
    await world.update_edge.handle(
        UpdateEdgeTypeCommand(edge_type_id=edge_id, label="Has"), PERSON
    )
    edge_entry = await world.newest(EDGE, edge_id)
    edge = await world.repos.edge_types.get(edge_id, scope=ContentFilter.everyone())
    assert edge is not None
    edge.soft_delete()
    await world.repos.edge_types.save(edge)

    with pytest.raises(NodeTypeNotFoundError):
        await world.undo.handle(
            UndoTypeChangeCommand(
                subject_kind=NODE, type_id=type_id, entry_id=entry.id
            ),
            PERSON,
        )
    with pytest.raises(EdgeTypeNotFoundError):
        await world.undo.handle(
            UndoTypeChangeCommand(
                subject_kind=EDGE, type_id=edge_id, entry_id=edge_entry.id
            ),
            PERSON,
        )


async def test_a_refusal_is_reported_and_a_conflict_is_raised(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rule the update refuses lists the fields; a conflict answers 409."""
    type_id = await world.node_type()
    await world.update_node.handle(
        UpdateNodeTypeCommand(node_type_id=type_id, label="Movie"), PERSON
    )
    entry = await world.newest(NODE, type_id)
    command = UndoTypeChangeCommand(
        subject_kind=NODE, type_id=type_id, entry_id=entry.id
    )

    async def refuse(*args: object, **kwargs: object) -> None:
        raise ValidationError("no")

    monkeypatch.setattr(UpdateNodeType, "handle", refuse, raising=False)
    refused = await world.undo.handle(command, PERSON)
    assert [(s.field, s.reason) for s in refused.skipped] == [
        ("label", SkipReason.NOT_ALLOWED)
    ]
    assert refused.restored == ()

    async def conflict(*args: object, **kwargs: object) -> None:
        raise ConflictError("changed")

    monkeypatch.setattr(UpdateNodeType, "handle", conflict, raising=False)
    with pytest.raises(ConflictError):
        await world.undo.handle(command, PERSON)


async def test_a_connection_type_renamed_alone_is_put_back(world: World) -> None:
    """Only the fields the entry changed are touched."""
    type_id = await world.edge_type()
    await world.update_edge.handle(
        UpdateEdgeTypeCommand(edge_type_id=type_id, label="Has"), PERSON
    )

    _, outcome = await world.undo_newest(EDGE, type_id)

    assert outcome.restored == ("label",)

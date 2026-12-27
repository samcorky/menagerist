"""Planning says which new rows share a name with an item the person has."""

import uuid
from typing import TYPE_CHECKING

from app.modules.transfer.adapters.persistence.in_memory_source_link_repository import (
    InMemorySourceLinkRepository,
)
from app.modules.transfer.application.extras import BundleExtras
from app.modules.transfer.application.pipeline import apply_bundle, plan_bundle
from app.modules.transfer.domain.bundle import (
    Bundle,
    BundleConnection,
    BundleItem,
    BundleItemType,
    BundleRelationshipType,
    BundleSource,
    NameLookup,
)
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.plan import ClashPolicy, Plan, PlanAction
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from tests.modules.conftest import Shared, Targets

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
FILM = BundleItemType(ref="film", slug="film", label="Film")
PERSON = BundleItemType(ref="person", slug="person", label="Person")
STARS = BundleRelationshipType(ref="stars", slug="stars", label="Stars")


def _row(ref: str, name: str, key: str | None = None) -> BundleItem:
    attributes = {} if key is None else {"code": key}
    return BundleItem(
        ref=ref, type_ref="film", name=name, source_key=key, attributes=attributes
    )


def _bundle(
    *items: BundleItem, connections: tuple[BundleConnection, ...] = ()
) -> Bundle:
    return Bundle(
        id="b",
        source=BundleSource(name="csv:film:code", key_field="code"),
        relationship_types=(STARS,),
        item_types=(FILM, PERSON),
        items=items,
        connections=connections,
    )


async def _targets(shared: Shared) -> Targets:
    t = shared.targets(ALICE)
    await t.graph.create_relationship_type(STARS, {})
    await t.graph.create_item_type(FILM, {})
    await t.graph.create_item_type(PERSON, {})
    return t


async def _have(
    t: Targets, name: str, type_slug: str = "film", **attrs: str
) -> uuid.UUID:
    item = BundleItem(ref="x", type_ref=type_slug, name=name, attributes=attrs)
    return (await t.graph.create_item(item, type_slug=type_slug)).entity_id


def _extras(
    *, namesakes: bool = True, leave_out: frozenset[str] = frozenset()
) -> BundleExtras:
    return BundleExtras(
        links=InMemorySourceLinkRepository(),
        owner_id=ALICE.id,
        namesakes=namesakes,
        leave_out=leave_out,
    )


async def _plan(t: Targets, bundle: Bundle, extras: BundleExtras) -> Plan:
    return await plan_bundle(
        bundle, t.presets, t.graph, clash=ClashPolicy.SKIP, extras=extras
    )


def _rows(plan: Plan) -> dict[str, tuple[PlanAction, str | None, str | None]]:
    return {
        e.ref: (e.action, e.namesake_name, e.reason)
        for e in plan.entities
        if e.kind is EntityKind.ITEM
    }


async def test_a_new_row_says_which_item_already_has_its_name(shared: Shared) -> None:
    """Case, accents and spacing aside; it is still created."""
    t = await _targets(shared)
    alien = await _have(t, "Alien")
    await _have(t, "Brazil", type_slug="person")

    plan = await _plan(
        t,
        _bundle(
            _row("row-1", "  alien "), _row("row-2", "Brazil"), _row("row-3", "Heat")
        ),
        _extras(),
    )

    assert _rows(plan) == {
        "row-1": (PlanAction.CREATE, "Alien", None),
        "row-2": (PlanAction.CREATE, None, None),
        "row-3": (PlanAction.CREATE, None, None),
    }
    assert next(e for e in plan.entities if e.ref == "row-1").namesake_id == alien


async def test_a_row_found_by_its_key_is_not_a_namesake(shared: Shared) -> None:
    """A row matched to the item it is, by its key field, is not flagged too."""
    t = await _targets(shared)
    await _have(t, "Alien", code="A1")

    plan = await _plan(t, _bundle(_row("row-1", "Alien", key="A1")), _extras())

    assert _rows(plan)["row-1"][:2] == (PlanAction.UNCHANGED, None)


async def test_rows_left_out_are_not_made_nor_is_what_joins_them(
    shared: Shared,
) -> None:
    """A row the person left out is skipped, with its connection."""
    t = await _targets(shared)
    await _have(t, "Alien")
    weaver = BundleItem(
        ref="weaver",
        type_ref="person",
        name="Sigourney Weaver",
        lookup=NameLookup.CREATE,
    )
    bundle = _bundle(
        _row("row-1", "Alien"),
        _row("row-2", "Heat"),
        weaver,
        connections=(
            BundleConnection(source_ref="row-1", target_ref="weaver", type_ref="stars"),
        ),
    )
    extras = _extras(leave_out=frozenset({"row-1", "row-9"}))

    plan = await _plan(t, bundle, extras)
    applied = await apply_bundle(plan, bundle, t.presets, t.graph, extras=extras)

    assert _rows(plan)["row-1"] == (PlanAction.SKIP, "Alien", "You left it out.")
    assert _rows(plan)["row-2"][0] is PlanAction.CREATE
    assert [e.action for e in plan.entities if e.kind is EntityKind.CONNECTION] == [
        PlanAction.SKIP
    ]
    # Sigourney Weaver is named only by the row left out, so is not made either.
    assert set(applied.item_ids) == {"row-2"}
    assert await t.graph.find_items_by_field("person", "name", "Sigourney Weaver") == []
    assert len(await t.graph.find_items_by_field("film", "name", "Alien")) == 1


async def test_only_a_csv_import_asks(shared: Shared) -> None:
    """Without `namesakes`, as for an example pack, nothing is looked up."""
    t = await _targets(shared)
    await _have(t, "Alien")

    plan = await _plan(t, _bundle(_row("row-1", "Alien")), _extras(namesakes=False))

    assert _rows(plan)["row-1"] == (PlanAction.CREATE, None, None)

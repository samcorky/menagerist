"""Saved views through the pipeline: made after the items they start from."""

import uuid
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from app.modules.transfer.application.extras import BundleExtras
from app.modules.transfer.application.pipeline import apply_bundle, plan_bundle
from app.modules.transfer.application.removal import RemovalTargets, inspect_record
from app.modules.transfer.domain.bundle import (
    Bundle,
    BundleItem,
    BundleItemType,
    BundleView,
)
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.plan import ClashPolicy, PlanAction
from app.modules.transfer.domain.run import EntityRecord
from app.modules.transfer.ports.targets import Created, Inspection, RemoveResult
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from tests.modules.conftest import Shared

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
PERSON = BundleItemType(ref="person", slug="person", label="Person")
ADA = BundleItem(ref="ada", type_ref="person", name="Ada")
AROUND = BundleView(
    ref="around", name="Around Ada", kind="connections", setup={}, start_ref="ada"
)
EVERYONE = BundleView(ref="everyone", name="Everyone", kind="timeline", setup={})


class FakeViewTarget:
    """Records the views it is asked to make."""

    def __init__(self) -> None:
        self.made: list[tuple[str, uuid.UUID | None]] = []

    async def create_view(
        self, spec: BundleView, *, start: uuid.UUID | None
    ) -> Created:
        """Note the view and where it starts."""
        self.made.append((spec.ref, start))
        return Created(entity_id=uuid.uuid7(), content={"name": spec.name})

    async def inspect(self, entity_id: uuid.UUID) -> Inspection | None:
        """Every view is gone; these tests never remove one."""
        return None

    async def remove(self, entity_id: uuid.UUID) -> RemoveResult:
        """Nothing to remove."""
        return RemoveResult.ALREADY_GONE


async def test_a_view_starting_from_an_item_left_out_is_left_out_too(
    shared: Shared,
) -> None:
    """It would start from nothing; the views that need no item are still made."""
    t = shared.targets(ALICE)
    bundle = Bundle(
        id="b", item_types=(PERSON,), items=(ADA,), views=(AROUND, EVERYONE)
    )
    plan = await plan_bundle(bundle, t.presets, t.graph, clash=ClashPolicy.SKIP)
    skipped = replace(
        plan,
        entities=tuple(
            replace(e, action=PlanAction.SKIP) if e.kind is EntityKind.ITEM else e
            for e in plan.entities
        ),
    )
    views = FakeViewTarget()

    await apply_bundle(
        skipped, bundle, t.presets, t.graph, extras=BundleExtras(views=views)
    )

    assert views.made == [("everyone", None)]


async def test_the_plan_leaves_out_a_view_whose_start_is_left_out(
    shared: Shared,
) -> None:
    """The plan says what applying will do, and why the view is not made."""
    t = shared.targets(ALICE)
    bundle = Bundle(
        id="b", item_types=(PERSON,), items=(ADA,), views=(AROUND, EVERYONE)
    )

    plan = await plan_bundle(
        bundle,
        t.presets,
        t.graph,
        clash=ClashPolicy.SKIP,
        extras=BundleExtras(leave_out=frozenset({"ada"})),
    )

    views = {e.ref: e for e in plan.entities if e.kind is EntityKind.VIEW}
    assert views["around"].action is PlanAction.SKIP
    assert views["around"].reason == (
        "Left out: the item it starts from is not being imported."
    )
    assert views["everyone"].action is PlanAction.CREATE


async def test_a_view_recorded_with_no_view_target_is_a_programming_error(
    shared: Shared,
) -> None:
    """Only examples record views, and they always pass a target."""
    t = shared.targets(ALICE)
    targets = RemovalTargets(
        presets=t.presets, graph=t.graph, collections=t.collections, others={}
    )
    record = EntityRecord(
        kind=EntityKind.VIEW,
        ref="around",
        label="Around Ada",
        entity_id=uuid.uuid7(),
        content_hash="x",
    )

    with pytest.raises(RuntimeError, match="no view target"):
        await inspect_record(record, targets)

"""A connection type's parent travels with it through import and export (#1106)."""

import uuid
from typing import TYPE_CHECKING

import pytest

from app.modules.transfer.application.pipeline import apply_bundle, plan_bundle
from app.modules.transfer.domain.bundle import Bundle, BundleRelationshipType
from app.modules.transfer.domain.errors import InvalidBundleError
from app.modules.transfer.domain.plan import ClashPolicy
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from tests.modules.conftest import Shared, Targets

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))


def _kind(
    ref: str, parent: str | None = None, field: str | None = None
) -> BundleRelationshipType:
    schema = None
    if field is not None:
        schema = {"type": "object", "properties": {field: {"type": "string"}}}
    return BundleRelationshipType(
        ref=ref, slug=ref, label=ref.title(), parent=parent, attributes_schema=schema
    )


FAMILY = _kind("family", field="since")
PARTNER = _kind("partner-of", parent="family", field="how")


async def _import(t: Targets, *kinds: BundleRelationshipType) -> None:
    bundle = Bundle(id="b", relationship_types=kinds)
    plan = await plan_bundle(bundle, t.presets, t.graph, clash=ClashPolicy.SKIP)
    await apply_bundle(plan, bundle, t.presets, t.graph)


async def _found(
    shared: Shared, actor: Actor
) -> dict[str, tuple[uuid.UUID, str | None]]:
    page = await shared.graph_repos.edge_types.list(
        scope=ContentFilter(user_id=actor.id), page=PageRequest(limit=50)
    )
    return {str(t.slug): (t.id, t.parent) for t in page.items}


async def test_a_parent_is_created_first_and_an_export_brings_it_along(
    shared: Shared,
) -> None:
    """In either order going in; the file coming out stands alone."""
    alice = shared.targets(ALICE)
    await _import(alice, PARTNER, FAMILY)
    found = await _found(shared, ALICE)
    assert found["partner-of"][1] == "family"

    read = await alice.graph.read_relationship_types([found["partner-of"][0]])

    by_ref = {t.ref: t for t in read}
    assert [t.slug for t in read] == ["partner-of", "family"]
    assert read[0].parent is not None
    assert by_ref[read[0].parent].slug == "family"
    await _import(shared.targets(BOB), *read)
    assert (await _found(shared, BOB))["partner-of"][1] == "family"


async def test_a_created_type_records_its_parent_only_when_it_has_one(
    shared: Shared,
) -> None:
    """So types installed before this hash as they did."""
    t = shared.targets(ALICE)

    top = await t.graph.create_relationship_type(FAMILY, {})
    sub = await t.graph.create_relationship_type(PARTNER, {}, parent_slug="family")

    assert "parent" not in top.content
    assert sub.content["parent"] == "family"


@pytest.mark.parametrize(
    ("kinds", "words"),
    [
        ((_kind("a", parent="a"),), "its own parent"),
        ((_kind("a", parent="gone"),), "not in the file"),
        (
            (_kind("a"), _kind("b", parent="a"), _kind("c", parent="b")),
            "only one level",
        ),
        ((FAMILY, _kind("c", parent="family", field="since")), "since"),
    ],
)
def test_a_file_must_keep_connection_parents_sound(
    kinds: tuple[BundleRelationshipType, ...], words: str
) -> None:
    """The same rules as item types."""
    with pytest.raises(InvalidBundleError, match=words):
        Bundle(id="b", relationship_types=kinds)

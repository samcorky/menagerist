"""What each shipped pack smart collection matches once the pack is installed.

The names are asserted exactly, so editing a pack's data in a way that changes the
answer is noticed.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    build_in_memory_collections_repos,
    in_memory_collection_stores,
)
from app.modules.collections.domain.collection import CollectionKind
from app.modules.examples.adapters.platform.file_pack_catalogue import FilePackCatalogue
from app.modules.examples.adapters.platform.in_memory_type_source_target import (
    InMemoryTypeSourceTarget,
)
from app.modules.examples.application.install_example_pack import (
    InstallExamplePack,
    InstallExamplePackCommand,
)
from app.modules.examples.application.uninstall_example_pack import (
    UninstallExamplePack,
    UninstallExamplePackCommand,
)
from app.modules.graph.application.get_computed_values import (
    GetComputedValues,
    GetComputedValuesQuery,
)
from app.modules.graph.application.prepare_query import prepare_query
from app.modules.transfer.domain.bundle import BundleConnection
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

if TYPE_CHECKING:
    from app.modules.collections.ports.unit_of_work import CollectionsRepos
    from tests.modules.examples.conftest import MakeWorld, World

_EVERYONE = ContentFilter.everyone()
_SMART = [
    ("games", "Still to try"),
    ("movies", "No poster yet"),
    ("parts", "Running low"),
    ("parts", "Bought again"),
    ("conventions", "Paid signatures"),
    ("movies", "Cinema nights"),
    ("recipes", "From a page"),
    ("royal-family", "Crowned since 1950"),
    ("places", "Meet in Bristol"),
    ("games", "Quick plays"),
    ("sets", "Still missing"),
]

# Smart collections that read a connection's own fields, count connections or both.
_CONNECTIONS = [
    ("conventions", "Paid signatures", 6),
    ("conventions", "Signed by three or more", 2),
    ("movies", "Cinema nights", 3),
    ("movies", "Seen more than once", 1),
    ("movies", "Dedicated", 1),
    ("recipes", "Three or more ingredients", 1),
    ("royal-family", "Crowned since 1950", 2),
    ("royal-family", "Married before 1900", 2),
    ("royal-family", "Married more than once", 2),
    ("places", "On foot", 2),
    ("games", "Played on two nights", 1),
    ("sets", "Still missing", 3),
]


class Rig:
    """A world whose collections are the real target over in-memory storage."""

    def __init__(self, world: World, repos: CollectionsRepos) -> None:
        self.world = world
        self.repos = repos
        self.target = CollectionPackTarget(
            in_memory_collection_stores(repos, world.graph_repos), world.actor
        )

    async def install(self, pack_id: str) -> None:
        """Install the pack."""
        await InstallExamplePack(
            self.world.uow,
            InMemoryAccessGuard(),
            self.world.catalogue,
            self.world.presets,
            self.world.graph,
            self.target,
            self.world.covers,
            InMemoryTypeSourceTarget(),
            views=self.world.views,
        ).handle(InstallExamplePackCommand(pack_id=pack_id), self.world.actor)

    async def uninstall(self, pack_id: str) -> None:
        """Remove the pack."""
        await UninstallExamplePack(
            self.world.uow,
            InMemoryAccessGuard(),
            self.world.catalogue,
            self.world.presets,
            self.world.graph,
            self.target,
            self.world.covers,
            views=self.world.views,
        ).handle(UninstallExamplePackCommand(pack_id=pack_id), self.world.actor)

    async def collections(self) -> dict[str, tuple[CollectionKind, dict[str, object]]]:
        """Return kind and definition by collection name."""
        found = (
            await self.repos.collections.list(
                scope=_EVERYONE, page=PageRequest(limit=100)
            )
        ).items
        return {c.name: (c.kind, c.definition or {}) for c in found}

    async def matches(self, name: str) -> list[str]:
        """Names of the items the smart collection `name` matches, sorted."""
        kind, definition = (await self.collections())[name]
        assert kind is CollectionKind.DYNAMIC
        return await self.search(definition)

    async def search(self, definition: dict[str, object]) -> list[str]:
        """Names of the items a query matches, sorted."""
        resolved, warnings = await prepare_query(
            self.world.graph_repos,
            definition,
            datetime.now(UTC).date(),
            scope=_EVERYONE,
        )
        assert warnings == []
        hits = await self.world.graph_repos.nodes.search(
            scope=_EVERYONE, resolved=resolved, after=None, limit=500
        )
        return sorted(hit.node.name for hit in hits)


async def _rig(make_world: MakeWorld, *pack_ids: str) -> Rig:
    catalogue = FilePackCatalogue()
    packs = []
    for pack_id in pack_ids:
        pack = await catalogue.get(pack_id)
        assert pack is not None
        packs.append(pack)
    return Rig(make_world(*packs), build_in_memory_collections_repos())


async def test_still_to_try_is_owned_games_never_played(
    make_world: MakeWorld,
) -> None:
    """Owned (a condition is recorded; the wishlist has none) and never played.

    This is the pack's former hand-built list.
    """
    rig = await _rig(make_world, "games")
    await rig.install("games")

    assert await rig.matches("Still to try") == [
        "Cobbled Streets: The Canal Expansion",
        "Slow Parcel Panic",
        "Thornfield Heist",
    ]


async def test_still_to_try_follows_the_data(make_world: MakeWorld) -> None:
    """Playing a game takes it off the list; it is a rule, not a list."""
    rig = await _rig(make_world, "games")
    await rig.install("games")
    items = {
        n.name: n.id
        for n in await rig.world.graph_repos.nodes.list(
            scope=_EVERYONE, after=None, limit=100
        )
    }
    night = items["Autumn game night"]
    await rig.world.graph.create_connection(
        BundleConnection(source_ref="g", target_ref="n", type_ref="played-at"),
        source_id=items["Thornfield Heist"],
        target_id=night,
        type_slug="games-played-at",
    )

    assert await rig.matches("Still to try") == [
        "Cobbled Streets: The Canal Expansion",
        "Slow Parcel Panic",
    ]


async def test_films_without_a_poster_are_found_by_the_missing_connection(
    make_world: MakeWorld,
) -> None:
    """A poster is `memorabilia-for` a film, so the film is the target end."""
    rig = await _rig(make_world, "movies")
    await rig.install("movies")

    assert await rig.matches("No poster yet") == [
        "Marmalade",
        "The Night Bus Sessions",
    ]


async def test_running_low_compares_each_part_with_its_own_reorder_level(
    make_world: MakeWorld,
) -> None:
    """Stock at or under `reorder_at` (a `ref`), so the solder reel (1 of 1) counts.

    The old hand-built list also held the 470 uF capacitor (12 in stock, reorder
    at 10), which is above its level and so no longer matches.
    """
    rig = await _rig(make_world, "parts")
    await rig.install("parts")

    assert await rig.matches("Running low") == [
        "10-turn trimmer potentiometer",
        "LM317 voltage regulator",
        "Solder wire, 0.8 mm, 100 g reel",
    ]


async def test_bought_again_finds_parts_bought_twice_from_one_supplier(
    make_world: MakeWorld,
) -> None:
    """Two connections to the same supplier count; two suppliers do not."""
    rig = await _rig(make_world, "parts")
    await rig.install("parts")

    assert await rig.matches("Bought again") == [
        "10k resistor, 0.25 W",
        "1N4007 diode",
    ]


async def test_a_build_shows_totals_read_from_its_connections(
    make_world: MakeWorld,
) -> None:
    """The Pico build is kept with the totals of what its parts cost and need."""
    rig = await _rig(make_world, "parts")
    await rig.install("parts")

    found = (
        await rig.repos.collections.list(scope=_EVERYONE, page=PageRequest(limit=100))
    ).items
    build = next(c for c in found if c.name == "Pico reaction game build")

    assert [(m["type"], m["on"]) for m in build.summary or []] == [
        ("parts-supplied-by", "connections"),
        ("parts-used-in", "connections"),
    ]


@pytest.mark.parametrize(("pack_id", "name", "count"), _CONNECTIONS)
async def test_collections_read_what_a_connection_holds_or_how_many_there_are(
    make_world: MakeWorld, pack_id: str, name: str, count: int
) -> None:
    """Each finds items by a connection's fields or by how many connections it has."""
    rig = await _rig(make_world, pack_id)
    await rig.install(pack_id)

    assert len(await rig.matches(name)) == count


async def test_music_collections_read_connection_fields_and_counts(
    make_world: MakeWorld,
) -> None:
    """Music links to movies, so both are installed."""
    rig = await _rig(make_world, "movies", "music")
    await rig.install("movies")
    await rig.install("music")

    assert await rig.matches("Full line-ups") == ["The Velvet Static"]
    assert await rig.matches("Signed on the cover") == ["Night Drive"]
    assert await rig.matches("Vocalists") == ["Ines Calloway"]


@pytest.mark.parametrize(("pack_id", "name"), _SMART)
async def test_a_pack_smart_collection_goes_with_the_pack_and_comes_back(
    make_world: MakeWorld, pack_id: str, name: str
) -> None:
    """Uninstall removes it; reinstalling gives the same answer."""
    rig = await _rig(make_world, pack_id)
    await rig.install(pack_id)
    before = await rig.matches(name)

    await rig.uninstall(pack_id)
    assert name not in await rig.collections()

    await rig.install(pack_id)
    assert await rig.matches(name) == before
    assert before != []


async def test_the_wishlist_is_everything_marked_wanted(
    make_world: MakeWorld,
) -> None:
    """The former hand-built list, now Status is Wanted on any item type."""
    rig = await _rig(make_world, "games")
    await rig.install("games")

    assert await rig.matches("Wishlist") == ["Gilded Moth", "Saltmarsh Express"]


async def test_the_other_games_collections_stay_manual(
    make_world: MakeWorld,
) -> None:
    """Only collections with an honest rule in the pack's data converted."""
    rig = await _rig(make_world, "games")
    await rig.install("games")

    kinds = {name: kind for name, (kind, _) in (await rig.collections()).items()}

    assert kinds == {
        "Wishlist": CollectionKind.DYNAMIC,
        "Games for two": CollectionKind.MANUAL,
        "Family game night": CollectionKind.MANUAL,
        "Still to try": CollectionKind.DYNAMIC,
        "Played on two nights": CollectionKind.DYNAMIC,
        "Quick plays": CollectionKind.DYNAMIC,
    }


async def _storage(make_world: MakeWorld) -> Rig:
    rig = await _rig(make_world, "games", "storage")
    await rig.install("games")
    await rig.install("storage")
    return rig


async def test_busy_places_hold_three_or_more_things(make_world: MakeWorld) -> None:
    """Counting what is located in a place finds the crowded shelf."""
    rig = await _storage(make_world)

    assert await rig.matches("Holding three or more") == ["Top shelf"]


async def test_not_put_away_is_owned_games_with_no_place(
    make_world: MakeWorld,
) -> None:
    """Owned games that no room, shelf or box contains; wanted games are left out."""
    rig = await _storage(make_world)

    assert await rig.matches("Not put away yet") == [
        "Cobbled Streets: The Canal Expansion",
        "Ministry of Mild Mischief",
        "Slow Parcel Panic",
    ]


async def test_everything_anywhere_in_the_living_room(make_world: MakeWorld) -> None:
    """Locations nest, so one condition with a depth finds all that is inside."""
    rig = await _storage(make_world)
    items = {
        n.name: n.id
        for n in await rig.world.graph_repos.nodes.list(
            scope=_EVERYONE, after=None, limit=100
        )
    }
    inside = {
        "kind": "connection",
        "mode": "to",
        "relationship": "storage-located-in",
        "direction": "out",
        "item": str(items["Living room"]),
    }

    def where(**extra: object) -> dict[str, object]:
        return {"v": 1, "where": {"op": "and", "children": [inside | extra]}}

    assert await rig.search(where()) == ["Tall bookcase"]
    assert await rig.search(where(depth=4)) == [
        "Lantern Harbour",
        "Pocket Orchard",
        "Tall bookcase",
        "Tea Clipper Race",
        "Tin box",
        "Top shelf",
    ]


async def test_each_set_counts_what_you_own_against_what_it_has(
    make_world: MakeWorld,
) -> None:
    """Members counts every volume; Owned leaves out the ones marked Wanted."""
    rig = await _rig(make_world, "sets")
    await rig.install("sets")
    items = {
        n.name: n.id
        for n in await rig.world.graph_repos.nodes.list(
            scope=_EVERYONE, after=None, limit=100
        )
    }
    read = GetComputedValues(
        rig.world.graph_repos,
        InMemoryAccessGuard(),
        today=lambda: datetime.now(UTC).date(),
    )

    async def counts(name: str) -> dict[str, object]:
        values = await read.handle(
            GetComputedValuesQuery(node_id=items[name]), rig.world.actor
        )
        return {v.key: v.value for v in values}

    assert await counts("The Marrowby Mysteries") == {"members": 6, "owned": 4}
    assert await counts("Tin Soldiers of the Line") == {"members": 4, "owned": 4}
    assert await counts("Orchard Fruit Cards") == {"members": 4, "owned": 3}


async def test_still_missing_lists_the_wanted_volumes_of_every_set(
    make_world: MakeWorld,
) -> None:
    """Wanted, and part of a set: a rule over the data, not a list."""
    rig = await _rig(make_world, "sets")
    await rig.install("sets")

    assert await rig.matches("Still missing") == [
        "Bramley",
        "The Last Garden Party",
        "The Tuesday Poisoning",
    ]

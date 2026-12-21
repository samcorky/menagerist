"""The search sources for saved fields, example packs and users.

Each source asks the owning module's use case, so what the person may see is the
owner's call: these use the real access guard with real in-memory adapters.
"""

import uuid
from datetime import UTC, datetime

import pytest

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.bridges import search_sources
from app.entrypoints.api.shared.bridges.search_sources import (
    ExamplePackSource,
    ItemTypeSource,
    SavedFieldSource,
    ScheduledTaskSource,
    UserSource,
)
from app.modules.examples.adapters.platform.in_memory_pack_catalogue import (
    InMemoryPackCatalogue,
)
from app.modules.examples.application.list_example_packs import ListExamplePacks
from app.modules.examples.domain.pack import ExamplePack
from app.modules.examples.ports.unit_of_work import ExampleRepos
from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.application.list_node_types import ListNodeTypes
from app.modules.graph.domain.node_type import NodeType
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.modules.identity.adapters.persistence.in_memory_api_token_repository import (
    InMemoryApiTokenRepository,
)
from app.modules.identity.adapters.persistence.in_memory_device_repository import (
    InMemoryDeviceRepository,
)
from app.modules.identity.adapters.persistence.in_memory_session_repository import (
    InMemorySessionRepository,
)
from app.modules.identity.adapters.persistence.in_memory_sign_in_attempt_repository import (  # noqa: E501
    InMemorySignInAttemptRepository,
)
from app.modules.identity.adapters.persistence.in_memory_user_repository import (
    InMemoryUserRepository,
)
from app.modules.identity.application.list_users import ListUsers
from app.modules.identity.domain.avatar import Avatar, AvatarSource
from app.modules.identity.domain.user import Role, User
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.modules.presets.adapters.persistence.in_memory_preset_repository import (
    InMemoryPresetRepository,
)
from app.modules.presets.application.list_presets import ListPresets
from app.modules.presets.domain.preset import Preset
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.modules.scheduling.adapters.persistence.in_memory_job_run_reader import (
    InMemoryJobRunReader,
)
from app.modules.scheduling.adapters.persistence.in_memory_store import (
    InMemorySchedulingStore,
)
from app.modules.scheduling.adapters.platform.cron_evaluator import (
    CronScheduleEvaluator,
)
from app.modules.scheduling.adapters.platform.in_memory_schedule_source import (
    InMemoryScheduleSource,
)
from app.modules.scheduling.application.list_jobs import ListJobs
from app.modules.scheduling.domain.registry import JobRegistry
from app.modules.search.domain.search_hit import SearchKind
from app.modules.transfer.adapters.persistence.in_memory_run_repository import (
    InMemoryRunRepository,
)
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError
from app.shared_kernel.jobs import JobDefinition

ALICE = Actor(id=uuid.UUID(int=101), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=102), roles=frozenset({"member"}))
ADMIN = Actor(id=uuid.UUID(int=100), roles=frozenset({"admin"}))


def _preset(
    owner: uuid.UUID,
    label: str,
    *,
    kind: str = "field",
    description: str | None = None,
) -> Preset:
    return Preset.create(
        owner_id=owner,
        kind=kind,
        label=label,
        description=description,
        definition={"options": ["x"]} if kind == "choice_list" else {},
    )


async def _saved_fields(*presets: Preset) -> SavedFieldSource:
    repos = PresetRepos(presets=InMemoryPresetRepository())
    for preset in presets:
        await repos.presets.add(preset)
    return SavedFieldSource(ListPresets(repos, get_access_guard()))


# --- Saved fields -------------------------------------------------------------


async def test_saved_fields_match_the_name_ignoring_case_and_accents() -> None:
    """Typing without the accent finds the saved field, and says what kind it is."""
    source = await _saved_fields(
        _preset(ALICE.id, "Édition"),
        _preset(ALICE.id, "Grades", kind="choice_list"),
    )

    hits = await source.find("EDITION", 10, ALICE)

    assert [(h.kind, h.title, h.group) for h in hits] == [
        (SearchKind.SAVED_FIELD, "Édition", "field")
    ]


async def test_saved_fields_match_the_description() -> None:
    """A word only in the description still finds the saved field."""
    kept = _preset(
        ALICE.id,
        "Condition",
        kind="choice_list",
        description="Mint, good or poor",
    )
    source = await _saved_fields(kept, _preset(ALICE.id, "Rating"))

    hits = await source.find("mint", 10, ALICE)

    assert [(h.ref, h.description, h.group) for h in hits] == [
        (str(kept.id), "Mint, good or poor", "choice_list")
    ]


async def test_saved_fields_report_the_three_kinds() -> None:
    """A field, a field set and a choice list each carry their own kind."""
    source = await _saved_fields(
        _preset(ALICE.id, "Zed field"),
        _preset(ALICE.id, "Zed set", kind="field_set"),
        _preset(ALICE.id, "Zed list", kind="choice_list"),
    )

    hits = await source.find("zed", 10, ALICE)

    assert {h.title: h.group for h in hits} == {
        "Zed field": "field",
        "Zed set": "field_set",
        "Zed list": "choice_list",
    }


async def test_saved_fields_are_the_callers_own() -> None:
    """Another person's saved fields are never found."""
    source = await _saved_fields(
        _preset(ALICE.id, "Alice only"), _preset(BOB.id, "Bob only")
    )

    assert [h.title for h in await source.find("only", 10, ALICE)] == ["Alice only"]
    assert [h.title for h in await source.find("only", 10, BOB)] == ["Bob only"]


async def test_saved_fields_are_read_in_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """A match beyond the first page is still found."""
    monkeypatch.setattr(search_sources, "_MATCH_PAGE", 2)
    presets = [_preset(ALICE.id, f"Field {n}") for n in range(5)]
    source = await _saved_fields(*presets)

    hits = await source.find("field", 10, ALICE)

    assert len(hits) == 5


# --- Item types ---------------------------------------------------------------


def _node_type(slug: str, label: str, description: str | None = None) -> NodeType:
    return NodeType.create(
        owner_id=ALICE.id, slug=slug, label=label, description=description
    )


async def _item_types(*node_types: NodeType) -> ItemTypeSource:
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    for node_type in node_types:
        await repos.node_types.add(node_type)
    return ItemTypeSource(ListNodeTypes(repos, get_access_guard()))


async def test_item_types_match_label_slug_and_description() -> None:
    """Any of the three finds the type, ignoring case and accents."""
    source = await _item_types(
        _node_type("film", "Movie"),
        _node_type("book", "Livre"),
        _node_type("record", "Vinyl", description="Albums on a Café turntable"),
    )

    assert [h.title for h in await source.find("MOVIE", 10, ALICE)] == ["Movie"]
    assert [h.ref for h in await source.find("book", 10, ALICE)] == ["book"]
    assert [h.title for h in await source.find("cafe", 10, ALICE)] == ["Vinyl"]
    assert await source.find("zeppelin", 10, ALICE) == []


async def test_item_types_are_read_in_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """A match beyond the first page is still found."""
    monkeypatch.setattr(search_sources, "_MATCH_PAGE", 2)
    source = await _item_types(
        *[_node_type(f"type-{n}", f"Type {n}") for n in range(5)]
    )

    hits = await source.find("type", 10, ALICE)

    assert len(hits) == 5


# --- Scheduled tasks ----------------------------------------------------------


def _tasks() -> ScheduledTaskSource:
    registry = JobRegistry(
        [
            JobDefinition(
                job_key="backup.create",
                title="Back up everything",
                description="Saves a full copy.",
            ),
            JobDefinition(
                job_key="cafe.check", title="Café check", description="Looks at cafés"
            ),
        ]
    )
    return ScheduledTaskSource(
        ListJobs(
            InMemoryJobRunReader(InMemorySchedulingStore()),
            get_access_guard(),
            registry,
            InMemoryScheduleSource({}),
            CronScheduleEvaluator(),
        )
    )


async def test_scheduled_tasks_match_the_title_and_the_description() -> None:
    """Either one finds the task, ignoring case and accents, as before."""
    source = _tasks()

    by_title = await source.find("CAFE", 10, ADMIN)
    by_description = await source.find("full copy", 10, ADMIN)

    assert [(h.kind, h.ref) for h in by_title] == [
        (SearchKind.SCHEDULED_TASK, "cafe.check")
    ]
    assert [h.ref for h in by_description] == ["backup.create"]
    assert await source.find("zeppelin", 10, ADMIN) == []


async def test_scheduled_tasks_are_for_those_who_may_read_them() -> None:
    """A member is refused, so the search leaves the kind out."""
    with pytest.raises(ForbiddenError):
        await _tasks().find("backup", 10, ALICE)


# --- Example packs ------------------------------------------------------------


def _packs() -> ExamplePackSource:
    catalogue = InMemoryPackCatalogue()
    catalogue.add(
        ExamplePack(id="vinyl"), name="Record collection", description="Albums, labels"
    )
    catalogue.add(
        ExamplePack(id="recipes"), name="Recipe box", description="Cooking by course"
    )
    return ExamplePackSource(
        ListExamplePacks(
            ExampleRepos(runs=InMemoryRunRepository()),
            get_access_guard(),
            catalogue,
        )
    )


async def test_example_packs_match_the_name_and_the_description() -> None:
    """Either the pack's name or its description finds it."""
    source = _packs()

    by_name = await source.find("RECORD", 10, ALICE)
    by_description = await source.find("course", 10, ALICE)

    assert [(h.kind, h.ref, h.title) for h in by_name] == [
        (SearchKind.EXAMPLE_PACK, "vinyl", "Record collection")
    ]
    assert [(h.ref, h.description) for h in by_description] == [
        ("recipes", "Cooking by course")
    ]


async def test_example_packs_find_nothing_for_other_words() -> None:
    """A word in neither the name nor the description finds nothing."""
    assert await _packs().find("zeppelin", 10, ALICE) == []


# --- Users --------------------------------------------------------------------


async def _users() -> UserSource:
    repos = IdentityRepos(
        users=InMemoryUserRepository(),
        sessions=InMemorySessionRepository(),
        attempts=InMemorySignInAttemptRepository(),
        tokens=InMemoryApiTokenRepository(),
        devices=InMemoryDeviceRepository(),
    )
    for username, display_name, role in (
        ("alice", "Alice Émile", Role.MEMBER),
        ("jsmith", "Jo Smith", Role.ADMIN),
    ):
        user = User.create(
            username=username,
            display_name=display_name,
            password_hash="x",
            role=role,
            now=datetime(2026, 11, 16, tzinfo=UTC),
        )
        if username == "jsmith":
            user.set_avatar(
                Avatar(
                    version="0123456789abcdef",
                    source=AvatarSource.CAT,
                    updated_at=datetime(2026, 11, 16, tzinfo=UTC),
                )
            )
        await repos.users.add(user)
    return UserSource(ListUsers(repos, get_access_guard()))


async def test_an_administrator_finds_users_by_name_or_username() -> None:
    """The display name (accent-insensitive) and the sign-in name both match."""
    source = await _users()

    by_name = await source.find("emile", 10, ADMIN)
    by_username = await source.find("jsmith", 10, ADMIN)

    assert [(h.kind, h.title, h.description) for h in by_name] == [
        (SearchKind.USER, "Alice Émile", "@alice")
    ]
    assert [h.title for h in by_username] == ["Jo Smith"]


async def test_an_administrator_finds_users_by_role_too() -> None:
    """The accounts list matches the role as well, so the search is no narrower."""
    source = await _users()

    assert [h.title for h in await source.find("admin", 10, ADMIN)] == ["Jo Smith"]


async def test_user_search_hit_carries_avatar_version() -> None:
    """A person's row can show their picture, or their initials without one."""
    source = await _users()

    with_picture = await source.find("jsmith", 10, ADMIN)
    without = await source.find("alice", 10, ADMIN)

    assert [h.avatar_version for h in with_picture] == ["0123456789abcdef"]
    assert [h.avatar_version for h in without] == [None]


async def test_users_are_for_administrators_only() -> None:
    """A member is refused, so the search leaves the kind out with no hint of it."""
    source = await _users()

    with pytest.raises(ForbiddenError):
        await source.find("alice", 10, ALICE)


async def test_a_user_hit_carries_no_more_than_the_users_page_shows() -> None:
    """A hit holds an id, names, the role and picture; no credentials or locks."""
    source = await _users()

    (found,) = await source.find("alice", 10, ADMIN)

    assert set(vars(found)) == {
        "kind",
        "ref",
        "title",
        "description",
        "group",
        "group_title",
        "slug",
        "item_count",
        "attributes",
        "via_item",
        "via_text",
        "in_collection",
        "favourite",
        "avatar_version",
        "score",
    }
    assert found.attributes is None
    assert found.group == "member"

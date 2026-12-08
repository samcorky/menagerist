import pytest

from app.entrypoints.api.shared.access_guard import get_access_guard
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
from app.modules.graph.application.create_node_type import (
    CreateNodeType,
    CreateNodeTypeCommand,
)
from app.modules.graph.application.delete_node_type import (
    DeleteNodeType,
    DeleteNodeTypeCommand,
)
from app.modules.graph.domain.errors import (
    InvalidSchemaError,
    NodeTypeSlugConflictError,
)
from app.modules.graph.domain.type_settings import TypeSettings
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork


def _make_uow() -> tuple[InMemoryUnitOfWork[GraphRepos], GraphRepos]:
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    return InMemoryUnitOfWork(repos), repos


async def test_create_node_type_persists_and_commits() -> None:
    """CreateNodeType adds the node type to the repository and commits."""
    uow, repos = _make_uow()
    use_case = CreateNodeType(uow, InMemoryAccessGuard())

    nt = await use_case.handle(
        CreateNodeTypeCommand(slug="film", label="Film"),
        SYSTEM_ACTOR,
    )

    stored = await repos.node_types.get(nt.id, scope=ContentFilter.everyone())
    assert stored is not None
    assert stored.id == nt.id
    assert uow.committed is True


async def test_create_node_type_persists_attributes_schema() -> None:
    """CreateNodeType stores a valid JSON Schema when provided."""
    uow, repos = _make_uow()
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "year": {"title": "Year", "type": "number"},
        },
    }
    use_case = CreateNodeType(uow, InMemoryAccessGuard())

    nt = await use_case.handle(
        CreateNodeTypeCommand(slug="film", label="Film", attributes_schema=schema),
        SYSTEM_ACTOR,
    )

    stored = await repos.node_types.get(nt.id, scope=ContentFilter.everyone())
    assert stored is not None
    assert stored.attributes_schema == schema


async def test_create_node_type_raises_on_invalid_schema() -> None:
    """CreateNodeType rejects a schema that is not valid JSON Schema."""
    uow, _ = _make_uow()
    use_case = CreateNodeType(uow, InMemoryAccessGuard())

    with pytest.raises(InvalidSchemaError):
        await use_case.handle(
            CreateNodeTypeCommand(
                slug="film",
                label="Film",
                attributes_schema={"type": "not-a-valid-type"},
            ),
            SYSTEM_ACTOR,
        )


async def test_create_node_type_raises_on_slug_conflict() -> None:
    """CreateNodeType raises NodeTypeSlugConflictError when slug already exists."""
    uow, _ = _make_uow()
    use_case = CreateNodeType(uow, InMemoryAccessGuard())
    await use_case.handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )

    with pytest.raises(NodeTypeSlugConflictError):
        await use_case.handle(
            CreateNodeTypeCommand(slug="film", label="Duplicate"),
            SYSTEM_ACTOR,
        )


async def test_create_node_type_succeeds_after_delete_of_same_slug() -> None:
    """A deleted node type stops reserving its slug; the live one wins afterwards."""
    uow, repos = _make_uow()
    first = await CreateNodeType(uow, InMemoryAccessGuard()).handle(
        CreateNodeTypeCommand(slug="film", label="Film"), SYSTEM_ACTOR
    )
    await DeleteNodeType(uow, get_access_guard()).handle(
        DeleteNodeTypeCommand(node_type_id=first.id), SYSTEM_ACTOR
    )

    second = await CreateNodeType(uow, InMemoryAccessGuard()).handle(
        CreateNodeTypeCommand(slug="film", label="Film again"), SYSTEM_ACTOR
    )

    assert second.id != first.id
    current = await repos.node_types.get_by_slug("film", scope=ContentFilter.everyone())
    assert current is not None
    assert current.id == second.id

    with pytest.raises(NodeTypeSlugConflictError):
        await CreateNodeType(uow, InMemoryAccessGuard()).handle(
            CreateNodeTypeCommand(slug="film", label="Third"), SYSTEM_ACTOR
        )


async def test_create_node_type_raises_on_malformed_metadata() -> None:
    """CreateNodeType rejects a wrongly typed `x-menagerist` member."""
    uow, _ = _make_uow()
    use_case = CreateNodeType(uow, InMemoryAccessGuard())

    with pytest.raises(InvalidSchemaError):
        await use_case.handle(
            CreateNodeTypeCommand(
                slug="film",
                label="Film",
                attributes_schema={"type": "object", "x-menagerist": {"layout": {}}},
            ),
            SYSTEM_ACTOR,
        )


async def test_create_node_type_rejects_highlight_of_unknown_field() -> None:
    """CreateNodeType rejects a highlight that names a field that does not exist."""
    uow, _ = _make_uow()
    use_case = CreateNodeType(uow, InMemoryAccessGuard())

    with pytest.raises(InvalidSchemaError):
        await use_case.handle(
            CreateNodeTypeCommand(
                slug="film",
                label="Film",
                attributes_schema={
                    "type": "object",
                    "properties": {},
                    "x-menagerist": {"highlights": {"card": [{"key": "director"}]}},
                },
            ),
            SYSTEM_ACTOR,
        )


async def test_create_node_type_keeps_an_icon_and_colour() -> None:
    """CreateNodeType stores the icon and colour it is given."""
    uow, repos = _make_uow()

    nt = await CreateNodeType(uow, InMemoryAccessGuard()).handle(
        CreateNodeTypeCommand(
            slug="film", label="Film", icon="clapperboard", colour="red"
        ),
        SYSTEM_ACTOR,
    )

    stored = await repos.node_types.get(nt.id, scope=ContentFilter.everyone())
    assert stored is not None
    assert (stored.icon, stored.colour) == ("clapperboard", "red")


async def test_create_node_type_keeps_the_settings_it_is_given() -> None:
    """CreateNodeType stores the type's own settings."""
    uow, repos = _make_uow()
    use_case = CreateNodeType(uow, InMemoryAccessGuard())

    result = await use_case.handle(
        CreateNodeTypeCommand(
            slug="poster",
            label="Poster",
            settings=TypeSettings(card_style="picture"),
        ),
        SYSTEM_ACTOR,
    )

    assert result.settings == TypeSettings(card_style="picture")
    assert result.effective_settings is not None
    assert result.effective_settings.card_style == "picture"
    stored = await repos.node_types.get(result.id, scope=ContentFilter.everyone())
    assert stored is not None
    assert stored.settings == TypeSettings(card_style="picture")

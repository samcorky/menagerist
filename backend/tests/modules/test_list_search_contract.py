"""The lists searched by a repository answer `q` as the shared contract says.

One set of rows and queries, run against the in-memory repository and the Postgres one
of each list, so the two cannot drift apart.
"""

import json
import uuid
from typing import TYPE_CHECKING, Any

import pytest

from app.modules.collections.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_collection_repository import (  # noqa: E501
    InMemoryCollectionRepository,
)
from app.modules.collections.domain.collection import Collection
from app.modules.graph.adapters.persistence.edge_type_repository import (
    SqlAlchemyEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.adapters.persistence.node_type_repository import (
    SqlAlchemyNodeTypeRepository,
)
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node_type import NodeType
from app.modules.presets.adapters.persistence.in_memory_preset_repository import (
    InMemoryPresetRepository,
)
from app.modules.presets.adapters.persistence.preset_repository import (
    SqlAlchemyPresetRepository,
)
from app.modules.presets.domain.preset import Preset
from app.platform.shared_data import shared_data_path
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession

CONTRACT = json.loads(
    shared_data_path("contracts/list-search.json").read_text("utf-8")
)["lists"]
OWNER = uuid.UUID(int=101)
EVERYONE = ContentFilter.everyone()


def _collection(row: dict[str, Any]) -> Collection:
    return Collection.create(
        name=row["label"],
        slug=Slug(row["slug"]),
        owner_id=OWNER,
        description=row["description"],
    )


def _item_type(row: dict[str, Any]) -> NodeType:
    return NodeType.create(
        owner_id=OWNER,
        slug=row["slug"],
        label=row["label"],
        description=row["description"],
    )


def _connection_type(row: dict[str, Any]) -> EdgeType:
    return EdgeType.create(
        owner_id=OWNER,
        slug=row["slug"],
        label=row["label"],
        reverse_label=row["reverse_label"],
        description=row["description"],
    )


def _saved_field(row: dict[str, Any]) -> Preset:
    return Preset.create(
        owner_id=OWNER,
        kind="field",
        label=row["label"],
        description=row["description"],
        definition={"property": {"type": "string"}},
    )


def _label(entity: Any) -> str:  # noqa: ANN401
    return str(getattr(entity, "label", None) or entity.name)


# Each list: how a row becomes an entity, its two repositories, and the label it is
# told by. The Postgres repository is built from a session.
LISTS: dict[str, tuple[Callable[..., Any], Callable[[], Any], Callable[..., Any]]] = {
    "collections": (
        _collection,
        InMemoryCollectionRepository,
        SqlAlchemyCollectionRepository,
    ),
    "item_types": (
        _item_type,
        InMemoryNodeTypeRepository,
        SqlAlchemyNodeTypeRepository,
    ),
    "connection_types": (
        _connection_type,
        InMemoryEdgeTypeRepository,
        SqlAlchemyEdgeTypeRepository,
    ),
    "saved_fields": (
        _saved_field,
        InMemoryPresetRepository,
        SqlAlchemyPresetRepository,
    ),
}

CASES = [
    pytest.param(name, case, id=f"{name}: {case['name']}")
    for name, spec in CONTRACT.items()
    for case in spec["cases"]
]


async def _found(repository: Any, q: str) -> list[str]:  # noqa: ANN401
    page = await repository.list(scope=EVERYONE, page=PageRequest(limit=50), q=q)
    return sorted(_label(entity) for entity in page.items)


async def _filled(name: str, repository: Any) -> None:  # noqa: ANN401
    build = LISTS[name][0]
    for row in CONTRACT[name]["rows"]:
        await repository.add(build(row))


@pytest.mark.parametrize(("name", "case"), CASES)
async def test_the_in_memory_list_answers_as_the_contract_says(
    name: str, case: dict[str, Any]
) -> None:
    """Each query finds the rows the contract names."""
    repository = LISTS[name][1]()
    await _filled(name, repository)

    assert await _found(repository, case["q"]) == sorted(case["finds"])


@pytest.mark.integration
@pytest.mark.parametrize(("name", "case"), CASES)
async def test_the_postgres_list_answers_as_the_contract_says(
    name: str, case: dict[str, Any], db_session: AsyncSession
) -> None:
    """The database agrees with the in-memory list on every query."""
    repository = LISTS[name][2](db_session)
    await _filled(name, repository)

    assert await _found(repository, case["q"]) == sorted(case["finds"])

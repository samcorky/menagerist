"""What changed in a person's items that they did not do themselves (#1109)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.modules.graph.adapters.api.dependencies import get_graph_repos, get_graph_uow
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.domain.history import ChangeCause, HistoryEntry, HistoryKind
from app.modules.graph.domain.node import Node
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from app.modules.graph.ports.unit_of_work import GraphRepos


def _client(repos: GraphRepos) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_graph_uow] = lambda: create_in_memory_graph_uow(repos)
    app.dependency_overrides[get_graph_repos] = lambda: repos
    return TestClient(app)


def _yesterday() -> str:
    return (datetime.now(UTC) - timedelta(days=1)).isoformat()


async def test_the_changes_since_a_time_leave_out_the_persons_own_edits() -> None:
    """Their edits are not news; an import is."""
    repos = build_in_memory_graph_repos()
    client = _client(repos)
    client.post("/api/v1/nodes", json={"name": "Alien"})
    imported = Node.create(owner_id=uuid.UUID(int=1), name="Dune")
    assert repos.history is not None
    await repos.history.add(
        HistoryEntry.for_item(
            imported,
            HistoryKind.ITEM_CREATED,
            SYSTEM_ACTOR,
            cause=ChangeCause.IMPORT,
        )
    )

    counted = client.get("/api/v1/nodes/changes", params={"since": _yesterday()})

    assert counted.status_code == 200, counted.text
    assert counted.json() == [
        {"action": "created", "cause": "import", "via_token": False, "items": 1}
    ]


def test_nothing_is_counted_from_a_time_that_has_not_come() -> None:
    """A time after every change gives an empty list."""
    client = _client(build_in_memory_graph_repos())
    client.post("/api/v1/nodes", json={"name": "Alien"})
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()

    counted = client.get("/api/v1/nodes/changes", params={"since": tomorrow})

    assert counted.json() == []


def test_repositories_that_keep_no_history_count_nothing() -> None:
    """The store is optional on the bundle."""
    repos = build_in_memory_graph_repos()
    repos.history = None

    counted = _client(repos).get(
        "/api/v1/nodes/changes", params={"since": _yesterday()}
    )

    assert counted.json() == []


@pytest.mark.parametrize("since", [None, "not-a-time"])
def test_a_time_to_count_from_is_required(since: str | None) -> None:
    """Without one, or with nonsense, the request is refused."""
    client = _client(build_in_memory_graph_repos())

    refused = client.get(
        "/api/v1/nodes/changes", params={} if since is None else {"since": since}
    )

    assert refused.status_code == 422

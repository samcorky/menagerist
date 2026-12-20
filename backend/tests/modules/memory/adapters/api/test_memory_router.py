"""`/me/memory`: what the app remembers for a person, over HTTP."""

from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import UUID, uuid7

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.memory.adapters.api.dependencies import (
    get_get_my_memory_use_case,
    get_sync_memory_list_use_case,
)
from app.modules.memory.adapters.persistence.in_memory_memory_repository import (
    InMemoryMemoryRepository,
)
from app.modules.memory.adapters.persistence.unit_of_work import (
    create_in_memory_memory_uow,
)
from app.modules.memory.application.get_my_memory import GetMyMemory
from app.modules.memory.application.sync_memory_list import SyncMemoryList

if TYPE_CHECKING:
    from fastapi import FastAPI

BASE = "/api/v1/me/memory"
SEARCHES = f"{BASE}/palette.searches/sync"

type AsUser = Callable[..., None]


def make_app(repo: InMemoryMemoryRepository) -> FastAPI:
    """The app wired to an in-memory store."""
    app: FastAPI = create_app()
    guard = get_access_guard()
    app.dependency_overrides[get_get_my_memory_use_case] = lambda: GetMyMemory(
        repo, guard
    )
    app.dependency_overrides[get_sync_memory_list_use_case] = lambda: SyncMemoryList(
        create_in_memory_memory_uow(repo), guard
    )
    return app


@pytest.fixture
def repo() -> InMemoryMemoryRepository:
    """One store shared by every person in a test."""
    return InMemoryMemoryRepository()


def client_for(
    as_user: AsUser, repo: InMemoryMemoryRepository, user: UUID | None = None
) -> TestClient:
    """A client signed in as `user` (a new person by default)."""
    app = make_app(repo)
    as_user(app, user or uuid7(), "member")
    return TestClient(app)


def _entry(text: str, *, removed: bool = False) -> dict[str, object]:
    return {
        "key": text.lower(),
        "value": {} if removed else {"text": text},
        "removed": removed,
    }


def test_a_new_person_remembers_nothing(
    as_user: AsUser, repo: InMemoryMemoryRepository
) -> None:
    """The first read is empty and is never cached."""
    response = client_for(as_user, repo).get(BASE)

    assert response.status_code == 200
    assert response.json() == {"lists": {}}
    assert response.headers["cache-control"] == "private, no-store"


def test_a_sync_merges_and_the_read_shows_it(
    as_user: AsUser, repo: InMemoryMemoryRepository
) -> None:
    """What a device sends comes back newest first, stamped by the server."""
    client = client_for(as_user, repo)

    response = client.post(
        SEARCHES, json={"entries": [_entry("Alien"), _entry("Dune")]}
    )

    assert response.status_code == 200
    assert [e["key"] for e in response.json()] == ["dune", "alien"]
    assert response.json()[0]["value"] == {"text": "Dune"}
    assert response.json()[0]["removed"] is False
    listed = client.get(BASE).json()["lists"]
    assert [e["key"] for e in listed["palette.searches"]] == ["dune", "alien"]


def test_another_device_sees_the_first_devices_entries_and_forgets_together(
    as_user: AsUser, repo: InMemoryMemoryRepository
) -> None:
    """Two clients of one person share a list, and forgetting reaches both."""
    me = uuid7()
    phone, laptop = client_for(as_user, repo, me), client_for(as_user, repo, me)
    phone.post(SEARCHES, json={"entries": [_entry("Dune")]})

    assert [e["key"] for e in laptop.post(SEARCHES, json={"entries": []}).json()] == [
        "dune"
    ]
    forgotten = laptop.post(SEARCHES, json={"entries": [_entry("Dune", removed=True)]})

    assert forgotten.json()[0]["removed"] is True
    assert phone.post(SEARCHES, json={"entries": []}).json()[0]["removed"] is True


def test_one_person_never_reaches_anothers_memory(
    as_user: AsUser, repo: InMemoryMemoryRepository
) -> None:
    """Reading and syncing are by the signed-in person only."""
    alice, bob = client_for(as_user, repo), client_for(as_user, repo)
    alice.post(SEARCHES, json={"entries": [_entry("Dune")]})

    assert bob.get(BASE).json() == {"lists": {}}
    assert bob.post(SEARCHES, json={"entries": []}).json() == []


def test_the_list_is_bounded(as_user: AsUser, repo: InMemoryMemoryRepository) -> None:
    """Past its limit the oldest are dropped, whoever sent them."""
    client = client_for(as_user, repo)

    response = client.post(
        SEARCHES, json={"entries": [_entry(f"q{n}") for n in range(9)]}
    )

    assert [e["key"] for e in response.json()] == [f"q{n}" for n in range(8, 2, -1)]


@pytest.mark.parametrize(
    ("path", "body", "status"),
    [
        (f"{BASE}/palette.nope/sync", {"entries": []}, 404),
        (SEARCHES, {"entries": [{"key": "x", "value": {}, "removed": False}]}, 400),
        (
            SEARCHES,
            {"entries": [{"key": "x", "value": {"text": 1}, "removed": False}]},
            422,
        ),
        (SEARCHES, {"entries": [], "extra": 1}, 422),
        (SEARCHES, {"entries": [{"key": "x", "at": "2026-01-01T00:00:00Z"}]}, 422),
    ],
    ids=[
        "unknown list",
        "missing field",
        "wrong type",
        "stray body field",
        "stray entry field",
    ],
)
def test_bad_requests_are_refused(
    as_user: AsUser,
    repo: InMemoryMemoryRepository,
    path: str,
    body: dict[str, object],
    status: int,
) -> None:
    """An unknown list is not found; an entry that fits no list is refused."""
    assert client_for(as_user, repo).post(path, json=body).status_code == status

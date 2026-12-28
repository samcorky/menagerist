from typing import TYPE_CHECKING, Annotated
from uuid import uuid7

import pytest
from fastapi import Depends, FastAPI
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.backup_dependencies import (
    get_media_files,
    get_setup_gate,
    get_user_media_files,
)
from app.entrypoints.api.shared.bridges.backup_setup_gate import first_run_restore_slot
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.backup.adapters.api.dependencies import (
    get_backup_store,
    get_backup_workspace,
    get_database_restorer,
    get_database_snapshot,
    get_restore_progress_store,
)
from app.modules.backup.adapters.api.user_dependencies import (
    get_user_backup_store,
    get_user_database_restorer,
    get_user_database_snapshot,
)
from app.modules.backup.adapters.media.in_memory_media_files import InMemoryMediaFiles
from app.modules.backup.adapters.persistence.in_memory_database_restorer import (
    InMemoryDatabaseRestorer,
)
from app.modules.backup.adapters.persistence.in_memory_database_snapshot import (
    InMemoryDatabaseSnapshot,
)
from app.modules.backup.adapters.persistence.in_memory_setup_gate import (
    InMemorySetupGate,
)
from app.modules.backup.adapters.persistence.in_memory_user_database_restorer import (
    InMemoryUserDatabaseRestorer,
)
from app.modules.backup.adapters.persistence.in_memory_user_database_snapshot import (
    InMemoryUserDatabaseSnapshot,
)
from app.modules.backup.adapters.storage.in_memory_backup_store import (
    InMemoryBackupStore,
)
from app.modules.backup.adapters.storage.in_memory_backup_workspace import (
    InMemoryBackupWorkspace,
)
from app.modules.backup.adapters.storage.in_memory_progress_store import (
    InMemoryProgressStore,
)
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from collections.abc import Iterator

    from app.modules.backup.ports.backup_store import BackupStore


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Build an isolated API client using in-memory backup adapters."""
    app = create_app()
    store = InMemoryBackupStore()
    target = InMemoryDatabaseRestorer("revision")
    progress = InMemoryProgressStore()
    app.dependency_overrides.update(
        {
            get_current_actor: lambda: Actor(id=uuid7(), roles=frozenset({"admin"})),
            get_backup_store: lambda: store,
            get_restore_progress_store: lambda: progress,
            first_run_restore_slot: lambda: None,
            get_backup_workspace: InMemoryBackupWorkspace,
            get_database_snapshot: lambda: InMemoryDatabaseSnapshot(
                "revision", {"data/users.ndjson": b"{}\n"}
            ),
            get_database_restorer: lambda: target,
            get_media_files: InMemoryMediaFiles,
            get_setup_gate: InMemorySetupGate,
        }
    )
    with TestClient(app) as test_client:
        yield test_client


def test_backup_create_verify_download_upload_delete(client: TestClient) -> None:
    """Administrative routes drive the same verified archive use cases."""
    created = client.post("/api/v1/backups", json={})
    assert created.status_code == 201, created.text
    backup_id = created.json()["id"]
    listing = client.get("/api/v1/backups")
    assert [row["id"] for row in listing.json()] == [backup_id]
    verified = client.post(f"/api/v1/backups/{backup_id}/verify")
    assert verified.status_code == 200
    assert verified.json()["findings"] == []
    download = client.get(f"/api/v1/backups/{backup_id}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/gzip"
    uploaded = client.post(
        "/api/v1/backups/upload",
        content=download.content,
        headers={"Content-Type": "application/gzip"},
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["id"] != backup_id
    assert client.delete(f"/api/v1/backups/{backup_id}").status_code == 204
    assert client.get(f"/api/v1/backups/{backup_id}/download").status_code == 404


def test_backup_member_is_forbidden(client: TestClient) -> None:
    """An ordinary member cannot list or create instance archives."""
    assert isinstance(client.app, FastAPI)
    client.app.dependency_overrides[get_current_actor] = lambda: Actor(
        id=uuid7(), roles=frozenset({"member"})
    )
    assert client.get("/api/v1/backups").status_code == 403
    assert client.post("/api/v1/backups", json={}).status_code == 403


@pytest.mark.parametrize(
    ("label", "slug"),
    [
        ("Before upgrade", "before-upgrade"),
        ("Café / Photos", "cafe-photos"),
        ("📚", "backup"),
        ('a"\r\nb', "a-b"),
    ],
)
def test_backup_download_filename(client: TestClient, label: str, slug: str) -> None:
    """Downloads have a safe label, creation date and unique archive id."""
    created = client.post("/api/v1/backups", json={"label": label}).json()
    response = client.get(f"/api/v1/backups/{created['id']}/download")
    expected = f"menagerist-{slug}-{created['created_at'][:10]}-{created['id']}.tar.gz"
    assert (
        response.headers["content-disposition"] == f'attachment; filename="{expected}"'
    )


def test_public_first_run_restore_then_closed_gate(client: TestClient) -> None:
    """Restored accounts close the anonymous restore path with no live restore API."""
    created = client.post("/api/v1/backups", json={}).json()
    archive = client.get(f"/api/v1/backups/{created['id']}/download").content
    response = client.post(
        "/api/v1/backups/restore",
        content=archive,
        headers={"Content-Type": "application/gzip"},
    )
    assert response.status_code == 204, response.text
    assert (
        client.post(
            "/api/v1/backups/restore",
            content=archive,
            headers={"Content-Type": "application/gzip"},
        ).status_code
        == 409
    )
    assert client.post(f"/api/v1/backups/{created['id']}/restore").status_code == 404


def test_restore_progress_is_not_found_before_any_restore(client: TestClient) -> None:
    """With nothing reported, the first-run page gets a plain 404."""
    response = client.get("/api/v1/backups/restore/progress")
    assert response.status_code == 404
    assert response.json()["detail"] == "No restore is in progress."


def test_restore_progress_reports_the_finished_restore(client: TestClient) -> None:
    """The setup page can still read the final state after the gate has closed."""
    created = client.post("/api/v1/backups", json={}).json()
    archive = client.get(f"/api/v1/backups/{created['id']}/download").content
    assert (
        client.post(
            "/api/v1/backups/restore",
            content=archive,
            headers={"Content-Type": "application/gzip"},
        ).status_code
        == 204
    )
    body = client.get("/api/v1/backups/restore/progress").json()
    assert body["outcome"] == "succeeded"
    assert body["percent"] == 100
    assert [phase["key"] for phase in body["phases"]] == [
        "verify",
        "database",
        "media",
    ]
    assert {phase["state"] for phase in body["phases"]} == {"done"}


def test_a_rejected_restore_is_reported_as_failed(client: TestClient) -> None:
    """A bad upload ends as failed, with the curated message and no internals."""
    response = client.post(
        "/api/v1/backups/restore",
        content=b"not an archive",
        headers={"Content-Type": "application/gzip"},
    )
    assert response.status_code >= 400
    body = client.get("/api/v1/backups/restore/progress").json()
    assert body["outcome"] == "failed"
    assert body["message"]
    assert "/" not in body["message"]


def test_cross_site_first_run_restore_is_refused(client: TestClient) -> None:
    """A third-party site cannot claim an empty instance through restoration."""
    assert (
        client.post(
            "/api/v1/backups/restore",
            content=b"unused",
            headers={
                "Origin": "https://foreign.example",
                "Sec-Fetch-Site": "cross-site",
            },
        ).status_code
        == 403
    )


def test_prune_has_explicit_preview(client: TestClient) -> None:
    """Preview retention without deleting archives."""
    for _ in range(3):
        assert client.post("/api/v1/backups", json={}).status_code == 201
    preview = client.post(
        "/api/v1/backups/prune", json={"keep_last": 1, "dry_run": True}
    )
    assert preview.status_code == 200, preview.text
    assert len(preview.json()["deleted"]) == 2
    assert len(client.get("/api/v1/backups").json()) == 3


def test_prune_with_if_match_deletes_only_what_the_preview_listed(
    client: TestClient,
) -> None:
    """A changed set of backups to delete answers 412 and deletes nothing."""
    for _ in range(3):
        assert client.post("/api/v1/backups", json={}).status_code == 201
    body = {"keep_last": 1}
    tag = client.post("/api/v1/backups/prune", json={**body, "dry_run": True}).headers[
        "ETag"
    ]
    assert client.post("/api/v1/backups", json={}).status_code == 201

    stale = client.post("/api/v1/backups/prune", json=body, headers={"If-Match": tag})

    assert stale.status_code == 412
    assert stale.json()["title"] == "RetentionChangedError"
    assert len(client.get("/api/v1/backups").json()) == 4
    fresh = client.post("/api/v1/backups/prune", json={**body, "dry_run": True})
    done = client.post(
        "/api/v1/backups/prune", json=body, headers={"If-Match": fresh.headers["ETag"]}
    )
    assert done.status_code == 200
    assert done.json()["deleted"] == fresh.json()["deleted"]
    assert len(client.get("/api/v1/backups").json()) == 1


def test_personal_export_download_isolation_and_import(client: TestClient) -> None:
    """Members can move their own content without reaching another user's archive."""
    assert isinstance(client.app, FastAPI)
    alice, bob = Actor(id=uuid7()), Actor(id=uuid7())
    node_id = uuid7()
    current = alice
    stores: dict[object, InMemoryBackupStore] = {}
    target = InMemoryUserDatabaseRestorer("revision")

    def personal_store(
        actor: Annotated[Actor, Depends(get_current_actor)],
    ) -> BackupStore:
        return stores.setdefault(actor.id, InMemoryBackupStore())

    client.app.dependency_overrides.update(
        {
            get_current_actor: lambda: current,
            get_user_backup_store: personal_store,
            get_user_database_snapshot: lambda: InMemoryUserDatabaseSnapshot(
                "revision",
                {
                    "nodes": [
                        {"id": node_id, "owner_id": alice.id, "name": "Alice's item"}
                    ],
                },
            ),
            get_user_database_restorer: lambda: target,
            get_user_media_files: InMemoryMediaFiles,
        }
    )
    exported = client.post("/api/v1/me/exports")
    assert exported.status_code == 201, exported.text
    backup_id = exported.json()["id"]
    path = f"/api/v1/me/exports/{backup_id}/download"
    downloaded = client.get(path)
    assert downloaded.status_code == 200
    current = bob
    assert client.get(path).status_code == 404
    assert client.get("/api/v1/me/import").json() == {"possible": True}
    imported = client.post(
        "/api/v1/me/import",
        content=downloaded.content,
        headers={"Content-Type": "application/gzip"},
    )
    assert imported.status_code == 204, imported.text
    assert str(target.tables["nodes"][0]["owner_id"]) == str(bob.id)
    assert str(target.tables["nodes"][0]["id"]) == str(node_id)
    assert client.get("/api/v1/me/import").json() == {"possible": False}
    assert (
        client.post(
            "/api/v1/me/import",
            content=downloaded.content,
            headers={"Content-Type": "application/gzip"},
        ).status_code
        == 409
    )
    assert stores[bob.id].summaries == {}


def test_personal_exports_are_listed_and_deleted_per_account(
    client: TestClient,
) -> None:
    """Each account lists and deletes only its own exports."""
    assert isinstance(client.app, FastAPI)
    alice, bob = Actor(id=uuid7()), Actor(id=uuid7())
    current = alice
    stores: dict[object, InMemoryBackupStore] = {}

    def personal_store(
        actor: Annotated[Actor, Depends(get_current_actor)],
    ) -> BackupStore:
        return stores.setdefault(actor.id, InMemoryBackupStore())

    client.app.dependency_overrides.update(
        {
            get_current_actor: lambda: current,
            get_user_backup_store: personal_store,
            get_user_database_snapshot: lambda: InMemoryUserDatabaseSnapshot(
                "revision", {}
            ),
            get_user_media_files: InMemoryMediaFiles,
        }
    )
    assert client.get("/api/v1/me/exports").json() == []
    first = client.post("/api/v1/me/exports").json()["id"]
    second = client.post("/api/v1/me/exports").json()["id"]

    listed = client.get("/api/v1/me/exports")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [second, first]
    assert set(listed.json()[0]) == {"id", "size", "created_at", "expires_at"}

    current = bob
    assert client.get("/api/v1/me/exports").json() == []
    other = client.delete(f"/api/v1/me/exports/{first}")
    assert other.status_code == 404
    assert other.headers["content-type"] == "application/problem+json"

    current = alice
    assert client.delete(f"/api/v1/me/exports/{first}").status_code == 204
    assert [row["id"] for row in client.get("/api/v1/me/exports").json()] == [second]
    assert client.get(f"/api/v1/me/exports/{first}/download").status_code == 404
    assert client.delete(f"/api/v1/me/exports/{first}").status_code == 404

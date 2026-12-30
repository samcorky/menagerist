"""`content`: import and export an account's items from the server's shell.

Each command acts as the named account, through the same use cases as its Import
page and its export, so the same checks, limits and history apply. An import runs
on the worker, as one started in the app does.
"""

import asyncio
import os
import sys
import uuid  # noqa: TC003 - cyclopts reads the annotations at run time
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path  # noqa: TC003 - cyclopts reads the annotations at run time
from typing import TYPE_CHECKING, Any, NoReturn

from app.entrypoints.cli import content_views as views
from app.modules.transfer.application.bundle_export import ExportBundleArchive
from app.modules.transfer.application.saved_mappings import ListSavedMappings
from app.modules.transfer.application.stored_imports import (
    DeleteItemImport,
    FitStoredMappings,
    GetItemImport,
    ListItemImports,
    PlanStoredBundleImport,
    PlanStoredItemImport,
    QueueImportUndo,
    QueueItemImport,
    UploadItemImport,
)
from app.platform.cli_output import Report
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import DomainError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Coroutine

    from app.modules.transfer.application.stored_imports import ItemImportView
    from app.modules.transfer.domain.item_import import ImportOptions, ItemImport
    from app.modules.transfer.domain.plan import Plan

_CHUNK = 1024 * 1024
_POLL_SECONDS = 1.0
# What a file's ending says it is; anything else is read as a CSV.
_CONTENT_TYPES = {".zip": "application/zip", ".json": "application/json"}


@dataclass(frozen=True, kw_only=True)
class Transfer:
    """The Import page's and the export's use cases, acting as one account."""

    actor: Actor
    upload: UploadItemImport
    delete: DeleteItemImport
    get: GetItemImport
    imports: ListItemImports
    plan_csv: PlanStoredItemImport
    plan_bundle: PlanStoredBundleImport
    fit: FitStoredMappings
    mappings: ListSavedMappings
    queue: QueueItemImport
    undo: QueueImportUndo
    export: ExportBundleArchive


async def _actor(username: str) -> Actor:
    """The account as the actor its own pages act as."""
    from app.modules.identity.adapters.persistence.unit_of_work import (
        create_identity_uow,
    )
    from app.modules.identity.domain.errors import UserNotFoundError
    from app.platform.database import get_session_factory

    async with create_identity_uow(get_session_factory()) as repos:
        user = await repos.users.get_by_username(username)
    if user is None:
        raise UserNotFoundError("That account does not exist.")
    return Actor(id=user.id, roles=frozenset({user.role.value}))


@asynccontextmanager
async def transfer(username: str) -> AsyncIterator[Transfer]:
    """The use cases built as the API builds them, over one fresh session.

    Tests swap this for one over the in-memory adapters.
    """
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
    from app.entrypoints.api.shared.bridges.transfer_media import get_media_pack_source
    from app.entrypoints.api.shared.bridges.transfer_targets import (
        get_collection_pack_target,
        get_graph_pack_target,
        get_preset_pack_target,
    )
    from app.modules.transfer.adapters.api import dependencies as wiring
    from app.modules.transfer.adapters.persistence.unit_of_work import (
        build_transfer_repos,
    )
    from app.platform.database import get_session_factory

    actor = await _actor(username)
    factory = get_session_factory()
    guard = get_access_guard()
    uow = wiring.get_transfer_uow(factory)
    store = wiring.get_import_file_store()
    archives = wiring.get_table_archives()
    uploads = wiring.get_table_uploads(store, archives)
    presets = get_preset_pack_target(factory, actor)
    graph = get_graph_pack_target(factory, actor)
    collections = get_collection_pack_target(factory, actor)
    jobs = get_job_queue()
    async with factory() as session:
        repos = build_transfer_repos(session)
        yield Transfer(
            actor=actor,
            upload=wiring.get_upload_item_import_use_case(uow, guard, store, archives),
            delete=wiring.get_delete_item_import_use_case(uow, guard, store),
            get=wiring.get_get_item_import_use_case(repos, guard),
            imports=wiring.get_list_item_imports_use_case(repos, guard),
            plan_csv=wiring.get_plan_stored_item_import_use_case(
                repos,
                guard,
                uploads,
                wiring.get_plan_item_import_use_case(repos, guard, presets, graph),
            ),
            plan_bundle=wiring.get_plan_stored_bundle_import_use_case(
                repos,
                guard,
                wiring.get_plan_stored_bundle_use_case(
                    guard,
                    wiring.get_bundle_archives(),
                    wiring.get_codecs(),
                    presets,
                    graph,
                    collections,
                ),
            ),
            fit=wiring.get_fit_stored_mappings_use_case(
                repos, guard, uploads, wiring.get_fit_mappings_use_case(guard, graph)
            ),
            mappings=wiring.get_list_saved_mappings_use_case(repos, guard),
            queue=wiring.get_queue_item_import_use_case(uow, guard, jobs),
            undo=wiring.get_queue_import_undo_use_case(uow, guard, jobs),
            export=wiring.get_export_bundle_archive_use_case(
                guard,
                wiring.get_codecs(),
                presets,
                graph,
                collections,
                get_media_pack_source(factory, actor),
            ),
        )


def _fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(1)


def _run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run the command, turning a refusal into a plain message and exit code 1."""
    from app.platform.database import run_async

    try:
        return run_async(coroutine)
    except DomainError as error:
        _fail(str(error))


# --- What each command shows -------------------------------------------------


def import_row(view: ItemImportView) -> dict[str, Any]:
    """One import as the views and `--json` show it."""
    item = view.item
    outcome = item.outcome
    return {
        "id": str(item.id),
        "filename": item.filename,
        "kind": item.kind.value,
        "status": item.status.value,
        "size": item.size,
        "created_at": item.created_at.isoformat(),
        "finished_at": item.finished_at.isoformat() if item.finished_at else None,
        "ahead": view.ahead,
        "percent": item.progress.percent if item.progress else None,
        "message": item.progress.message if item.progress else None,
        "items_added": outcome.items_added if outcome else None,
        "items_updated": outcome.items_updated if outcome else None,
        "items_deleted": outcome.items_deleted if outcome else None,
        "connections_added": outcome.connections_added if outcome else None,
        "files_added": outcome.files_added if outcome else None,
        "files_refused": outcome.files_refused if outcome else None,
        "failure": item.failure,
        "undoable": item.undoable,
        "undo_failure": item.undo_failure,
        "items_removed": item.undo.items_removed if item.undo else None,
    }


def plan_summary(plan: Plan, *, files: int | None = None) -> dict[str, Any]:
    """What an import would do: each kind of thing by what happens to it."""
    counts: dict[str, Counter[str]] = {}
    for entity in plan.entities:
        counts.setdefault(entity.kind.value, Counter())[entity.action.value] += 1
    return {
        "changes": {kind: dict(found) for kind, found in counts.items()},
        "blockers": [blocker.reason for blocker in plan.blockers],
        "files": files,
    }


# --- Importing -----------------------------------------------------------------


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            yield chunk


async def _upload(t: Transfer, path: Path) -> ItemImport:
    from datetime import UTC, datetime

    from app.modules.transfer.application.stored_imports import UploadItemImportCommand
    from app.modules.transfer.domain.item_import import import_kind

    return await t.upload.handle(
        UploadItemImportCommand(
            filename=path.name,
            chunks=_chunks(path),
            now=datetime.now(UTC),
            kind=import_kind(_CONTENT_TYPES.get(path.suffix.lower())),
        ),
        t.actor,
    )


async def _options(
    t: Transfer, item: ItemImport, item_type: str | None, mapping: str | None
) -> ImportOptions:
    """The saved mapping to import a CSV with: the one named, or one that fits."""
    from app.modules.transfer.application.mapping_fit import Fit
    from app.modules.transfer.application.saved_mappings import ListSavedMappingsQuery
    from app.modules.transfer.application.stored_imports import FitStoredMappingsQuery
    from app.modules.transfer.domain.item_import import ImportOptions
    from app.shared_kernel.paging import MAX_PAGE_ROWS

    if item_type is None:
        _fail("A CSV needs --item-type: the item type its rows become.")
    if mapping is None:
        fits = await t.fit.handle(
            FitStoredMappingsQuery(import_id=item.id, item_type=item_type), t.actor
        )
        full = [fit.mapping for fit in fits if fit.fit is Fit.FULL]
        if not full:
            _fail(
                "No saved mapping fits every column of this file. Save one on the"
                + " Import page, or name one with --mapping."
            )
        chosen = full[0]
    else:
        page = await t.mappings.handle(
            ListSavedMappingsQuery(item_type=item_type, limit=MAX_PAGE_ROWS), t.actor
        )
        named = [saved for saved in page.items if saved.name == mapping]
        if not named:
            _fail(f"There is no saved mapping called {mapping!r} for {item_type}.")
        chosen = named[0]
    settings = chosen.settings
    return ImportOptions(
        item_type=item_type,
        mapping=settings.mapping,
        connections=settings.connections,
        list_separator=settings.list_separator,
        day_month_order=settings.day_month_order,
        key_field=settings.key_field,
    )


async def _plan(
    t: Transfer, item: ItemImport, item_type: str | None, mapping: str | None
) -> tuple[dict[str, Any], ImportOptions | None]:
    from app.modules.transfer.application.stored_imports import (
        ItemImportQuery,
        StoredImportCommand,
    )
    from app.modules.transfer.domain.item_import import ImportKind

    if item.kind is ImportKind.BUNDLE:
        found = await t.plan_bundle.handle(ItemImportQuery(import_id=item.id), t.actor)
        return plan_summary(found.plan, files=found.files), None
    options = await _options(t, item, item_type, mapping)
    plan = await t.plan_csv.handle(
        StoredImportCommand(import_id=item.id, options=options), t.actor
    )
    return plan_summary(plan), options


async def _forget(t: Transfer, item: ItemImport) -> None:
    from app.modules.transfer.application.stored_imports import ItemImportQuery

    await t.delete.handle(ItemImportQuery(import_id=item.id), t.actor)


async def _import(
    username: str,
    path: Path,
    item_type: str | None,
    mapping: str | None,
    *,
    assume_yes: bool,
) -> ItemImportView:
    from datetime import UTC, datetime

    from app.modules.transfer.application.stored_imports import QueueItemImportCommand
    from app.platform.cli_output import emit_result
    from app.platform.cli_progress import activity, confirm

    async with transfer(username) as t:
        with activity(f"Reading {path.name}"):
            item = await _upload(t, path)
        try:
            with activity("Working out what it would do"):
                summary, options = await _plan(t, item, item_type, mapping)
            emit_result(
                Report(
                    value=summary,
                    title="Import plan",
                    rich=views.render_plan,
                    plain=views.plain_plan,
                )
            )
            if summary["blockers"]:
                _fail("Nothing was imported.")
            confirm(f"Import {path.name}?", assume_yes=assume_yes)
        except BaseException:
            await _forget(t, item)
            raise
        return await t.queue.handle(
            QueueItemImportCommand(
                import_id=item.id, options=options, now=datetime.now(UTC)
            ),
            t.actor,
        )


async def _pause() -> None:
    """The wait between reads of an import; tests stand in for the worker here."""
    await asyncio.sleep(_POLL_SECONDS)


async def _watch(
    username: str,
    import_id: uuid.UUID,
    update: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    """Read the import each second until the worker is done with it."""
    from app.modules.transfer.application.stored_imports import ItemImportQuery
    from app.modules.transfer.domain.item_import import WAITING, WORKING

    while True:
        async with transfer(username) as t:
            view = await t.get.handle(ItemImportQuery(import_id=import_id), t.actor)
        row = import_row(view)
        update(row)
        if view.item.status not in (*WAITING, *WORKING):
            return row
        await _pause()


def _follow(username: str, import_id: uuid.UUID) -> Report:
    """Show the worker's progress, then how it ended; exit 1 if it failed."""
    from app.platform.cli_progress import overall_bar

    seen: list[str] = []

    with overall_bar() as bar:

        def update(row: dict[str, Any]) -> None:
            line = views.progress_line(row)
            if bar is not None:
                bar(row["percent"] or 0, line)
            elif not seen or seen[-1] != line:
                print(line, flush=True)
            seen.append(line)

        row = _run(_watch(username, import_id, update))
    failed = row["status"] == "failed" or row["undo_failure"] is not None
    return Report(
        value=row,
        title="Import",
        rich=views.render_import,
        exit_code=1 if failed else 0,
    )


def import_file(
    path: Path,
    *,
    username: str,
    item_type: str | None = None,
    mapping: str | None = None,
    yes: bool = False,
    follow: bool = False,
) -> Report:
    """Import a CSV, or a file Menagerist exported, into an account's items.

    Args:
        path: The file: a CSV, a zip of a CSV and the files its rows name, or a
            zip or JSON file Menagerist exported.
        username: The account whose items it goes into.
        item_type: For a CSV, the item type its rows become.
        mapping: For a CSV, the saved mapping to use; else one that fits every column.
        yes: Import without asking, after showing what it would do.
        follow: Wait for the worker, showing its progress.
    """
    if not path.is_file():
        _fail(f"{path} is not a file.")
    view = _run(_import(username, path, item_type, mapping, assume_yes=yes))
    if follow:
        return _follow(username, view.item.id)
    return Report(value=import_row(view), title="Queued", rich=views.render_import)


def imports(
    *, username: str, id: uuid.UUID | None = None, follow: bool = False
) -> Report:
    """List an account's recent imports, or show one.

    Args:
        username: The account whose imports to show.
        id: The import to show; its id is in the list.
        follow: With `--id`, wait for the worker, showing its progress.
    """
    from app.modules.transfer.application.stored_imports import (
        ItemImportQuery,
        ListItemImportsQuery,
    )

    if id is not None:
        if follow:
            return _follow(username, id)

        async def _one() -> dict[str, Any]:
            async with transfer(username) as t:
                return import_row(
                    await t.get.handle(ItemImportQuery(import_id=id), t.actor)
                )

        return Report(value=_run(_one()), title="Import", rich=views.render_import)
    if follow:
        _fail("--follow needs --id: the import to wait for.")

    async def _list() -> list[dict[str, Any]]:
        async with transfer(username) as t:
            page = await t.imports.handle(ListItemImportsQuery(limit=50), t.actor)
            return [import_row(view) for view in page.items]

    title = f"Imports for {username}"
    return Report(
        value=_run(_list()),
        title=title,
        empty="No imports.",
        rich=views.render_imports(title),
    )


def undo(
    *, username: str, id: uuid.UUID, yes: bool = False, follow: bool = False
) -> Report:
    """Undo a finished import: what it added goes, and what it changed goes back.

    Args:
        username: The account the import belongs to.
        id: The import to undo.
        yes: Undo without asking.
        follow: Wait for the worker, showing its progress.
    """
    from datetime import UTC, datetime

    from app.modules.transfer.application.stored_imports import QueueImportUndoCommand
    from app.platform.cli_progress import confirm

    confirm("Undo this import?", assume_yes=yes)

    async def _undo() -> ItemImportView:
        async with transfer(username) as t:
            return await t.undo.handle(
                QueueImportUndoCommand(import_id=id, now=datetime.now(UTC)), t.actor
            )

    view = _run(_undo())
    if follow:
        return _follow(username, view.item.id)
    return Report(value=import_row(view), title="Queued", rich=views.render_import)


# --- Exporting -------------------------------------------------------------------


async def _export(
    username: str,
    output: Path,
    collections: list[uuid.UUID],
    *,
    keep_location: bool,
) -> int:
    from app.modules.transfer.application.bundle_export import ExportBundleArchiveQuery
    from app.modules.transfer.application.bundle_files import ExportBundleQuery

    query = (
        ExportBundleQuery(collection_ids=collections)
        if collections
        else ExportBundleQuery(item_query={"v": 1})
    )
    async with transfer(username) as t:
        chunks = await t.export.handle(
            ExportBundleArchiveQuery(export=query, remove_location=not keep_location),
            t.actor,
        )
        # Written beside the target and moved over it, so a failure leaves nothing.
        partial = output.with_name(f".{output.name}.partial")
        size = 0
        try:
            with partial.open("wb") as handle:
                async for chunk in chunks:
                    handle.write(chunk)
                    size += len(chunk)
            os.replace(partial, output)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    return size


def export(
    output: Path,
    *,
    username: str,
    collection: list[uuid.UUID] | None = None,
    keep_location: bool = False,
) -> Report:
    """Export an account's items, with their pictures and files, as a zip.

    It is the same file as the app's export, and imports again with
    `content import`.

    Args:
        output: The zip to write; replaced if it exists.
        username: The account whose items to export.
        collection: Export these collections instead of every item; repeat for more.
        keep_location: Keep where each photo was taken; it is removed by default.
    """
    from app.platform.cli_progress import activity

    with activity("Exporting"):
        size = _run(
            _export(username, output, collection or [], keep_location=keep_location)
        )
    return Report(
        value={"path": str(output), "size": size},
        title="Exported",
        rich=views.render_export,
    )

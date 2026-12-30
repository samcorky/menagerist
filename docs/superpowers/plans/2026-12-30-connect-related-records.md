# Connect What a Source Links, as One Undoable Run — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish #368 (link enriched records, such as cast, to items) and the smaller version of #1174 (link a field's value to an item). Three stacked PRs:

- **A:** connecting what a source links becomes one server-side, undoable run.
- **B:** it is offered where people already are.
- **C:** a field's hand-typed entries can link to items.

**Architecture:** Connecting from a source moves from a chain of browser calls into one enrichment use case. It reaches the graph through a bridge port built on the graph's own `CreateNode` and `CreateEdges`, and every change shares one history run id. The graph's existing `UndoRun` takes the run back once `EntryUndoer` learns to undo "item created", using the import undo's rules for what to keep. B and C reuse A's use case and dialog. Nothing knows about films, books, actors or authors: groups, connection types and item types all come from the source's record and the person's own types.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy, pytest and testcontainers, mypy strict; SvelteKit with Svelte 5 runes, Vitest, Playwright.

**Spec:**

- #368, including its 2026-11-30 comment (any relation, matched by remembered source id first, undo must remove what the apply created).
- #1174's 2026-12-06 decisions, and the note parking it until #368 and #1149 were done (#1149 is closed).
- The session discussion of 2026-12-30 that agreed A, B and C.

## Already built (do not rebuild)

- **A record's page** offers Connect for a linked record that is yours (#1183).
- **"Connect what {source} links" on an item's Sources card** (#1186): `frontend/src/lib/components/connect-related-dialog.svelte`, `src/lib/related-offers.ts`, `src/lib/record-connect.ts`, `src/lib/create-from-records.ts`.
  - It lists the record's related groups, each with the connection types whose limits allow the items.
  - Records that are yours are ticked; missing ones can be ticked to be created and linked.
  - It shows 20 at a time.
- **Roles kept on the connection** (#1185): `src/lib/link-detail.ts`, plus the connection type remembering its detail field (#1503).
- **Matching** by remembered source ids and shared identifiers (#360, #1010).
- **The background check** finds "connections you could make" (#1583): `src/lib/components/collection-gaps.svelte`, `src/lib/collection-gaps.ts`. Its row only opens the item.
- **History run ids and bulk undo:**
  - `backend/src/app/modules/graph/application/undo_run.py` (`UndoRun`, routed as `undo_bulk_run` in `graph/adapters/api/node/router.py`);
  - `undo_entry.py` (`EntryUndoer`: connections, item updates and deletes, media, source links);
  - `undo_import.py` (removes created items, keeping ones put to use, through `graph/ports/item_use.py`).

## Global Constraints

- **Generic only.** No code names a kind of record, relation or type. Domain wording comes from the source's record and the person's types (see the memory "No domain-specific code").
- **Backend layering:** `entrypoints → adapters → application → domain`. Modules talk through ports with in-memory siblings, and a bridge lives in `entrypoints/api/shared/bridges/`. Every use case sets an access stance and implements `_handle`.
- **API:** follow `docs/API_STYLE.md`. Widen before adding; one word per path segment; every model has an example. Run `poe dump-schema` then `poe lint-schema`, and regenerate the frontend client.
- **Coverage:** domain, application and shared kernel at 100%; adapters and platform at 95% (`poe coverage` in CI). Strict mypy and strict Svelte checking.
- **Pins:** new permissioned use cases go in `tests/architecture/test_permission_mapping.py`. New routes go in `tests/entrypoints/test_cross_user_isolation.py`.
- **Conventions:** British English; collector-facing words (design §24); screenshots in every PR, desktop and phone. A PR that finishes an issue says "Closes #N". No Claude markers in commits or PRs. No milestones on PRs.
- **Testing data:** never use the real database (port 5432) or the live instance (localhost:8080). Use in-memory adapters, testcontainers and the e2e stack.
- **Stacking:** use `gh stack`. Each layer's tests, e2e included, pass on their own.

## Review Focus

1. **Trust the source, not the browser.** The server re-reads the record's related groups. Titles, roles and "yours" come from the source and the person's links; a record not in the named group is refused. (A1, A2)
2. **Never a duplicate, never created unasked.** Exactly one linked item means connect. None means create only when a type to create as is given. Two or more is refused. (A2, C2, C3)
3. **Undo keeps what was put to use.** An item the run created is removed only if it hasn't been edited since and has no connection, file or collection from outside the run. (A3)
4. **A partial failure is still one run.** Whatever was done before a failure shares the run id, so Undo takes it back, and the answer says what failed. (A2)
5. **Other people's items and records are never read or counted.** (A2, A4, B2, C2)

---

## PR A — Connect on the server, as one undoable run (part of #368)

Branch `feat/connect-related-records`, from `main`.

### A1. Route

- [ ] `POST /api/v1/enrichment/items/{item_id}/links/{provider}/connections`, operation id `connect_related_records`. It is a noun under the item's existing link, `/items/{item_id}/links/{provider}`.
- [ ] Body: `groups`, each with:
  - `key` (the related group's key);
  - `connection_type` (slug) and `reverse`;
  - `records` (external ids);
  - `create_as` (item type slug, optional);
  - `detail_field` (connection field key, optional).
- [ ] Answer, per group: `connected`, `created`, `already_connected` and `failed` (each with the record's title and a reason), plus `run_id`.
- [ ] Errors are RFC 9457 problems through the existing base types:
  - item not found (404);
  - no link to that source (404);
  - an unknown group or a record not in it (422);
  - a connection type that doesn't allow the items (422, the existing limit error).
- [ ] The PR description names the routes checked before adding this one: the bulk connect `createEdges`, the source record lookup and `undo_bulk_run`. It explains why: creating items from records belongs to enrichment, not to the graph's bulk connect.

### A2. Use case `ConnectRelatedRecords` (enrichment application)

- [ ] Access: `Content(GraphPermission.ITEM_WRITE)`, or the enrichment write permission if one exists; decide by what the Sources card's Connect needs today, and pin it.
- [ ] Read the item's link to `provider`, then the record's related groups through the same cached lookup the dialog uses (`lookUpSourceRecord`'s use case).
- [ ] For each chosen record:
  - **yours** (exactly one of the person's items linked to it): connect it;
  - **missing:** create an item of `create_as`, link it to its record, then connect it;
  - **two or more:** failed, "You have it twice";
  - **not in the group:** refused before anything is written.
- [ ] One new run id for the whole request. Items are created with cause `ENRICHMENT` and the run id. Links record their history entry with the same run id. Connections are created through `CreateEdges` with the run id.
- [ ] The role goes into `detail_field` per connection, as `attributes_by_target` does today.
- [ ] A new port `RelatedItemsTarget` (create an item, connect many, both taking a run id), with an in-memory sibling and a bridge using the graph's `CreateNode` and `CreateEdges`.
- [ ] Widen `CreateEdgesCommand` with an optional `run_id`. Today `create_edges.py` makes its own with `uuid.uuid7()`; keep that as the default.
- [ ] The modules commit separately, so a failure partway leaves what's done under the run. Report it, and don't raise past the point where writing began.

### A3. Undo items a run created

- [ ] `EntryUndoer` handles `(SubjectKind.ITEM, HistoryKind.ITEM_CREATED)`: move the item to Recently deleted, as `DeleteNode` does.
- [ ] Keep it, with a `SkipReason`, if:
  - it changed after the entry (same rule as `CHANGED_SINCE`);
  - or it has a connection, file or collection membership not made by this run (`ItemUse`).
- [ ] Order in `UndoRun`: connections first, then items, so a created item's own connections from the run don't count as "put to use".
- [ ] Imports are still refused by `UndoRun` (`ChangeCause.IMPORT`). Check the undo of a single "item created" entry from an item's history behaves sensibly, or stays refused, and test whichever it is.

### A4. Frontend

- [ ] `connect-related-dialog.svelte` sends one request built from its ticks, instead of `createItemsFromRecords` plus `createEdges`.
- [ ] Remembering the detail field (`rememberField` via `updateEdgeType`) stays as it is.
- [ ] The success toast gets **Undo**, calling `undoBulkRun` with the answer's `run_id`, worded as the bulk actions' undo.
- [ ] Remove `create-from-records.ts` only if nothing else uses it. The connect box's create-from-sources (#1150) may.

### A5. Tests

- [ ] **Application, in-memory:** yours, missing, two copies, a record not in the group, no type to create as, a connection type that doesn't allow the items, already connected, a partial failure with one run id, another person's item never read.
- [ ] **Undo:** created items and connections go. An item edited since, connected elsewhere, given a file or put in a collection stays, with its reason. Undo twice is safe.
- [ ] **Router:** shapes and errors; a member without the permission gets 403; a token without the grant is refused.
- [ ] Update the permission mapping pin and the cross-user isolation table.
- [ ] **Postgres round trip:** connect, then undo (testcontainers).
- [ ] **Vitest:** the request built from the dialog's ticks.
- [ ] **E2E:** on an item matched to a stubbed source, connect one record that's yours and one that's created, then Undo. Both connections and the created item are gone.

### A6. Docs and screenshots

- [ ] Route and model descriptions with examples, and the regenerated `openapi.json`.
- [ ] A DECISIONS entry: connecting from a source is one undoable run; the server reads the record, not the browser.
- [ ] Screenshots: the dialog and the Undo toast, desktop and phone.

---

## PR B — Offer it where people are (closes #368)

Stacked on A.

### B1. After an enrich or fill-in

- [ ] When the review finishes for one item (`combined-review-dialog.svelte` and the one-source review), and a linked source has related groups with records that are yours and not connected, or missing:
  - show one line, "{Source} also links {n} {words from the groups}. Connect…";
  - it opens `connect-related-dialog` for that item and source.
- [ ] Words come from the groups' own labels; nothing is per kind.
- [ ] The line doesn't appear when nothing is left to connect, or when the read fails.

### B2. From the background check

- [ ] A "connections you could make" finding in `collection-gaps.svelte` gets **Connect**, opening the dialog with the finding's people ticked.
- [ ] After connecting, the finding is refreshed. The existing scan removes it once all are connected; check whether an immediate re-read is needed.

### B3. Tests and docs

- [ ] Vitest for when the line shows and its wording.
- [ ] E2E for both entry points.
- [ ] Design guidelines: where Connect is offered.
- [ ] Screenshots, desktop and phone.
- [ ] The PR says "Closes #368".

---

## PR C — Link a field's entries to items (closes #1174, smaller version)

Stacked on B. Hand-typed names only: source-linked people are covered by A and B.

### C1. Field setting

- [ ] In the type editor, a text field (or a list of text) can set **Link entries to**: a connection type and direction. The item type it points at comes from that connection type's limits.
- [ ] Stored in the field's `x-menagerist` meta through the existing schema meta helpers (`schema-meta.ts`, and the backend's matching reader), and validated: the connection type exists and its limits allow the field's own type.

### C2. Connect one entry

- [ ] On the item page, each entry of such a field shows whether it's linked.
- [ ] **Connect:**
  - exactly one of the person's items of the target type named the entry exactly (case and accents ignored, as search does): connect it;
  - none: offer to create it, and to fill it in from its own sources (#1149's flow);
  - several: the person chooses.
- [ ] Backend: a use case that finds the exact-name matches for an entry, within scope. Connecting uses `CreateEdges`, or A's port if creating, under one run id so it can be undone.

### C3. After an enrich

- [ ] When an enrich fills such a field, only certain matches (exactly one item of that name) connect by themselves, recorded under the enrich's run. Nothing is created without asking.

### C4. Drift

- [ ] An entry whose text no longer matches its connected item's name is marked "No longer matches {name}".
- [ ] A deleted linked item leaves the text, with the entry shown as not linked.
- [ ] Neither changes data by itself.

### C5. Tests and docs

- [ ] Domain and application tests for matching and the setting's validation.
- [ ] Router and permission tests.
- [ ] Vitest for the markers.
- [ ] E2E: set the field up, connect an existing item, create a new one, the drift marker.
- [ ] Design guidelines and `docs/field-types.md`.
- [ ] Screenshots.
- [ ] The PR says "Closes #1174".

Not in C (per #1174): Explore changes, and linking existing items in bulk.

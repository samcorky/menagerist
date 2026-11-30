# Enrichment Sources per Item Type, and the Enrich Button Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a person say which outside sources enrich each of their item types, and show an Enrich button on an item only where that applies, ending at a stored link between the item and one external record.

**Architecture:** The enrichment module owns a new `enrichment_type_sources` table (one row per owner, type slug and provider: record kind plus field mapping), so the graph module learns nothing about enrichment. New enrichment use cases set and read a type's sources, list what applies to an item (own type, else its parent's, only providers an admin has enabled, with the item's links), search candidates and link or unlink an item, all over the cached providers and `enrichment_links` from #939 and #940. The type editor gains an "Enrich from" section and the item page an Enrich button. Applying fetched values to the item is #359 (review) and is not here.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy and Alembic, pytest (in-memory and Postgres contract tests), SvelteKit with Svelte 5 runes, shadcn-svelte, Vitest.

**Spec:** GitHub issue #358, part of epic #356 (see its design table: mapping "remembered per item type", "a type may have more than one source", "every provider is off by default"). Related: #359 (review and mapping flow), #360 (links, done), #361 (cache, done), #366 and #367 (providers that will use the kinds).

## Global Constraints

- Stack on top of #943 (`gh stack add`), one PR per group below. No Claude markers in commits or PRs, no milestone on PRs, issues get a type via GraphQL. Backend uses `poe` with `--mode agent`; CI runs `poe coverage`, so locally run targeted tests, lint and strict mypy.
- Dependency direction `entrypoints -> adapters -> application -> domain`. Every use case sets an `access` stance and implements `_handle`; Content use cases fetch with `self.scope(actor)`. New stances are pinned in `tests/architecture/test_access_stances.py`.
- Every port has an in-memory sibling adapter; one contract test runs against both. Tests use `time_machine`, never injected clocks.
- Types are per owner (#321): a source belongs to one person's type. Another person's sources are never visible (every read scoped to the owner).
- Collector wording only (design §24): "source", "Enrich from", "Enrich", never provider, node or graph. Read §§1-3 and §24 of `frontend/DESIGN_GUIDELINES.md` before the frontend tasks.
- Types with no source look exactly as today: no button, no extra request on the item page beyond one cheap lookup that can be skipped when the type list already says there is none.
- British English, Python 3.14 typing, API follows `docs/API_STYLE.md`; after route changes run `poe dump-schema`, `poe lint-schema` and `poe generate-frontend-client`.
- Domain and application stay at 100% coverage, adapters 80%.

## Decisions to confirm before Task 1

1. **Where the config lives.** Recommended: own table in the enrichment module, keyed by `(owner_id, type_slug, provider)`. Alternative: a JSONB column on `node_types`, simpler but makes graph know enrichment and moves the mapping into every type response.
2. **Subtypes.** Recommended: a subtype uses its parent's sources until it sets its own (the same rule as colour and icon). A type with its own list never merges with the parent's.
3. **Where #358 stops.** Recommended: the button opens a picker (search, choose, link) and shows the linked record with Unlink; applying field values arrives with #359, where the button's "Enrich" step then continues into the review. Without #359 the button links only. If you would rather ship #359 first, Tasks 6 to 7 change to end in the review.
4. **Unlink** deletes the link row (the repository already has `remove`); no "unlinked" history.
5. **Mapping in this issue.** Stored as an opaque `{provider field: item field key}` object that the type editor can leave empty; #359 owns proposing and editing it. #358 validates shape and that targets are field keys of the type, nothing more.

## Review Focus

1. **Provider turned off after a type chose it:** the sources stay stored, the type editor still shows them as "off", the button disappears, a link already made is kept and nothing errors. (Tasks 2, 6, 7)
2. **A type or parent renamed, deleted or re-parented:** sources keyed by slug follow the type's slug (immutable); deleting a type removes its sources; a subtype whose parent changes picks up the new parent's sources. (Tasks 1, 2)
3. **Another person's type or item:** setting sources on, searching for, linking or unlinking someone else's type or item is a 404 and leaks nothing. (Tasks 2, 4)
4. **A kind the provider does not offer, or a provider that does not exist** (an old example pack, a removed provider): refused on write, ignored on read. (Tasks 2, 5)
5. **Two tabs, or link twice:** a second link to the same provider is the existing `ConflictError` (409), a repeated unlink is a quiet no-op, and the picker shows the current state after either. (Task 4)

---

## File Structure

| File | Responsibility |
|---|---|
| `enrichment/domain/type_source.py` (new) | `TypeSource`: type slug, provider, kind, mapping; validation |
| `enrichment/ports/type_source_repository.py` (new) | Port: `replace_for_type`, `list_for_type`, `list_for_types`, `remove_for_type` |
| `enrichment/adapters/persistence/{models,type_source_repository,in_memory_type_source_repository}.py` | Table and both repositories |
| `alembic/versions/<id>_enrichment_type_sources.py` (new) | Migration (down revision is the current head) |
| `enrichment/application/{set_type_sources,get_type_sources,list_item_sources,search_candidates,link_item,unlink_item}.py` (new) | Use cases |
| `enrichment/ports/{item_types,item_lookup}.py` (new) | Narrow read ports onto types and items, bridged in `entrypoints/api/shared/bridges/` |
| `enrichment/adapters/api/enrichment/{router,schemas}.py` (modify) | Routes below |
| `backup/...` (modify) | New table in personal export and import, instance backup rule |
| `examples/...` (modify) | Packs may carry `enrich_from` on an item type; parser, installer, version bump |
| `frontend/src/routes/library/item-types/+page.svelte` and a new `enrich-from-section.svelte` | "Enrich from" editor section |
| `frontend/src/routes/.../item/...` and `enrich-button.svelte`, `enrich-picker.svelte` | The button and picker |

## Routes (all under `/enrichment`)

- `GET /types/{slug}/sources`, `PUT /types/{slug}/sources`: read and replace a type's list.
- `GET /items/{item_id}/sources`: what applies to this item now (enabled sources, kinds, the item's links); empty list means no button.
- `POST /items/{item_id}/search` `{provider, text}`: candidates (503/429 mapped as `ProviderBusyError` and unavailable already are).
- `PUT /items/{item_id}/links/{provider}` `{external_id}`: link; `DELETE` same path: unlink.

---

## Group 1: Type sources (backend) - PR 1

### Task 1: TypeSource storage

**Files:** create `domain/type_source.py`, `ports/type_source_repository.py`, both repositories, migration; modify `models.py`, `unit_of_work.py` (`EnrichmentRepos` gains `type_sources`); tests `tests/modules/enrichment/domain/test_type_source.py`, `tests/modules/enrichment/adapters/test_type_source_repository.py`.

**Interfaces:**
- Produces: `TypeSource.create(owner_id, type_slug, provider, kind, mapping) -> TypeSource`; `TypeSourceRepository.replace_for_type(type_slug, sources, *, scope)`, `list_for_type(type_slug, *, scope) -> list[TypeSource]`, `list_for_types(slugs, *, scope) -> dict[str, list[TypeSource]]`, `remove_for_type(type_slug, *, scope)`.

- [ ] Write `test_type_source.py`: mapping must be an object of non-empty strings to non-empty strings; blank provider or kind refused; at most 50 mapping entries.
- [ ] Write the contract test (in-memory and Postgres): replace swaps the whole list atomically; one source per provider per type (duplicate is `ValidationError` before it reaches the database); another owner's rows invisible; two owners may use the same slug.
- [ ] Run both and watch them fail.
- [ ] Implement domain, port, in-memory and Postgres repositories; unique `(owner_id, type_slug, provider)`; replace deletes then inserts in one transaction.
- [ ] Add the Alembic migration; run `poe migrate` against a scratch database and the migration tests.
- [ ] Personal export and import: add the table to `OWNED_TABLES`, `USER_TABLES`, `OPTIONAL_TABLES`, the live-snapshot predicates (only sources whose type is live and the owner's), `_validate_references` (the type must exist in the archive), and a KEEP rule for the instance backup. Mirror the `enrichment_links` tests, including an archive from before the table and a cross-account refusal.
- [ ] Commit.

### Task 2: Setting and reading a type's sources

**Files:** create `application/{set_type_sources,get_type_sources,list_item_sources}.py`, `ports/item_types.py`, `ports/item_lookup.py`, the bridges, tests beside each.

**Interfaces:**
- Consumes: `ProviderRegistry`, `ProviderSettings` (enabled), `EnrichmentLinkRepository.list_for_item`, Task 1 repository.
- Produces: `SetTypeSources(command(type_slug, sources: list[SourceInput]))` returning the saved list; `GetTypeSources(query(type_slug))` returning sources each with `enabled: bool` and `kinds` for the editor; `ListItemSources(query(item_id))` returning `[ItemSource(provider, label, kind, kind_label, link: LinkSummary | None)]`.

- [ ] Tests (in-memory wiring): set rejects an unknown provider and a kind the provider lacks; accepts a provider that is currently off (Review Focus 1) and keeps it; mapping targets must be field keys in the type's effective schema; another person's type is `NotFoundError`.
- [ ] Tests for `ListItemSources`: own sources win over the parent's; a subtype with none uses the parent's; disabled providers are dropped; the item's existing link is attached; a type with no sources returns an empty list; another person's item is `NotFoundError`.
- [ ] Run, watch fail, implement, run, pass. Stances: set and get follow `update_node_type`; `ListItemSources` is a Content read (check the pin list and update it).
- [ ] Commit.

### Task 3: Routes for type sources and item sources

**Files:** modify `router.py`, `schemas.py`, `dependencies.py`; test `tests/modules/enrichment/adapters/test_sources_router.py`; regenerate schema and client.

- [ ] Router tests with in-memory wiring: each status (200, 404 other person's type, 409/422 for invalid kind), the response shapes, and that an empty type returns `[]` for `GET /items/{id}/sources`.
- [ ] Implement routes using the existing route class and examples (`API_STYLE.md`: operation ids, examples, descriptions in collector wording).
- [ ] `poe dump-schema`, `poe lint-schema`, `poe generate-frontend-client`; commit the generated client.
- [ ] Commit; `gh stack add` / submit; write the PR body from a file.

## Group 2: Link and unlink - PR 2

### Task 4: Search, link and unlink use cases and routes

**Interfaces:**
- Produces: `SearchCandidates(command(item_id, provider, text))` using the type's source kind and the cached provider; `LinkItem(command(item_id, provider, external_id))` creating `EnrichmentLink.create(..., fields={})`; `UnlinkItem(command(item_id, provider))` calling `remove`.

- [ ] Tests: search refuses a provider the item's type does not use or one that is off; blank text is a validation error, no request made; link twice is `ConflictError`; link to an external id the provider cannot find is refused (fetch by id through the provider); unlink twice is a no-op; another person's item is `NotFoundError` for all three; `ProviderBusyError` and unavailable errors pass through to their statuses.
- [ ] Run, watch fail, implement, pass; routes and router tests as in Task 3; pin the stances.
- [ ] Commit and submit.

## Group 3: Example packs and backup follow-through - PR 3

### Task 5: Packs carry `enrich_from`

**Files:** `examples/domain/pack.py`, `adapters/platform/pack_parser.py`, `application/install_example_pack.py`, `install_plan.py`, a port onto `SetTypeSources`, `packs/movies.json` and `packs/music.json` (and a pack schema/test that pins `version`).

- [ ] Tests: a pack with `enrich_from: [{provider, kind, mapping}]` on a type parses; an unknown field is rejected as today; installing it stores the sources and leaves every provider off; installing into an instance where the provider does not exist stores nothing and installs the rest (Review Focus 4); reinstalling is idempotent.
- [ ] Bump the pack `version`, update the pack tests that pin it, add the movies pack's `movie` and music pack's source only where a provider with that kind exists (Open Library only exists today, so add `enrich_from` to a books pack if there is one, otherwise leave packs unchanged and cover the feature with a test pack).
- [ ] Implement, run, commit, submit.

## Group 4: Frontend - PR 4 and PR 5

### Task 6: "Enrich from" in the type editor

- [ ] Read DESIGN_GUIDELINES §§1-3, §24 and the editor's existing section patterns (`parent-type-field.svelte`).
- [ ] Vitest tests first: lists only sources that are on, plus any already chosen that are now off (shown as "Off, ask your administrator"); choosing a source requires a kind (native select); removing a row; hidden entirely when no source is on and none chosen; saves through `PUT /enrichment/types/{slug}/sources`; subtype shows "Using Memorabilia's sources" until it adds its own.
- [ ] Implement `enrich-from-section.svelte`, wire it into the item types page; run `poe test-frontend`, `poe lint-frontend`, `poe typecheck-frontend`.
- [ ] Commit and submit.

### Task 7: The Enrich button and picker

- [ ] Vitest tests first: no button when `GET /items/{id}/sources` is empty (and no layout shift); one source opens the picker directly, several list them; the picker searches, shows title and subtitle, and linking shows the linked record with Unlink and "Choose a different match"; an already linked item shows "Re-enrich" and goes straight to fetch (hands over to #359's review when it lands, until then re-links nothing and shows the record); 429 and unavailable show the existing friendly error pattern; keyboard and screen reader labels.
- [ ] Implement `enrich-button.svelte` and `enrich-picker.svelte`; mobile layout checked at phone width.
- [ ] Add one Playwright end to end test for: turn a source on, set it on a type, see the button, link, unlink.
- [ ] Commit and submit.

## Group 5: Docs

### Task 8: Documentation

- [ ] `docs/DECISIONS.md`: the table-per-module choice, inheritance by parent, and unlink deletes.
- [ ] `docs/item-types.md`: a short "Enrich from" section in collector wording; `docs/DEPLOYING.md` needs nothing new.
- [ ] Update the PR bodies and the issue checklist on #358 and #356.

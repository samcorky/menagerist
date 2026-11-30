# Enrichment Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a person fill in an item from a source they have matched it to, by reviewing the source's values next to the item's, ticking what to accept, applying it, and undoing it.

**Architecture:** The server does the work. A pure comparison and hashing core in the shared kernel and a value conversion in the enrichment domain feed a preview use case and an apply and undo pair of use cases in the enrichment module. Items are read and written through a new `ItemFields` port, implemented in the graph bridge over the existing `UpdateNode` use case so validation and item write permission are reused. The browser is a thin review screen over three routes.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy, pytest (in-memory first); SvelteKit with Svelte 5 runes, shadcn-svelte, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-30-enrichment-review-design.md` (approved 2026-11-30), issue #359, part of epic #356. Builds on #939 to #947 (cache, links, type sources, link and unlink, the Sources card).

## Global Constraints

- Stack each task's PR with `gh stack add`, and give every PR a real title before `gh stack submit` (the auto title is the branch name). No Claude markers in commits or PRs, no milestone on PRs. Write PR bodies from a file. Frontend PRs carry screenshots (a temporary, uncommitted Playwright spec with the enrichment API answered by fixed data, then `gh pr edit --attach`).
- Backend: `poe` with `--mode agent`; targeted tests, lint and strict mypy locally, `poe coverage` runs in CI. Domain, application and shared kernel stay at 100%. Tests use `time_machine`, never injected clocks, and in-memory adapters first. Every use case sets an access stance; update the pins in `tests/architecture/test_access_stances.py` and `test_permission_mapping.py`, the cross-user isolation harness (`tests/entrypoints/test_cross_user_isolation.py`, with a `turn_on_films`-style prep for the positive controls) and the schema lint, then regenerate the OpenAPI file and client.
- No value from a source or an item is logged. British English throughout; collector wording (item, source, record), never provider or node.
- Frontend: Svelte 5 runes, native selects for fixed choices, `IconButton` for icon actions (Enrich uses `WandSparkles`), logic in plain exported functions with a Vitest test (components are not rendered under Vitest), the design guide's item section updated in the same PR.
- This is alpha software: take the simple option, record it in DECISIONS, tweak later.

## Review Focus

1. **A value that cannot be converted, or is huge.** A list of 5,000 subjects, a number for a text field, a string for a number field. It is not offered as a target (or is truncated to a stated cap for tags), never raises. (Tasks 1, 2)
2. **The item changed between preview and apply, or between apply and undo.** Apply with a stale version is refused (412) and writes nothing; undo of an item that has since changed is refused. (Task 3)
3. **A partly ticked apply.** Unticked fields keep their old hash, so the next preview offers them again. (Task 3)
4. **The item was edited to the source's value.** Status is `same`, not `conflict`. (Task 1)
5. **The source is down, the record has gone or merged, or its terms allow no storage.** Nothing is written, the item is untouched, and the error is the existing calm one. (Tasks 2, 3)
6. **The mapping names a field the type no longer has.** The row is shown as unmapped, not an error. (Task 2)

---

## File Structure

| File | Responsibility |
|---|---|
| `shared_kernel/field_hash.py` (new) | `value_hash`: a stable digest of a value |
| `shared_kernel/three_way.py` (new) | `FieldStatus` and `compare` |
| `enrichment/domain/conversion.py` (new) | `TargetKind`, `convert`: a source value to a target kind |
| `enrichment/domain/mapping.py` (new) | `propose_target`: where a source field goes by default |
| `enrichment/domain/review.py` (new) | `ReviewRow`, building rows from a record, an item and hashes |
| `enrichment/domain/enrichment_link.py` (modify) | `apply_fields`, `restore_fields` for the hashes |
| `enrichment/domain/provider.py` (modify) | `ProviderInfo.storage_allowed`, `attribution` |
| `enrichment/ports/item_fields.py` (new) | Read and write an item's name, description, tags and attributes |
| `enrichment/adapters/platform/in_memory_item_fields.py` (new) | In-memory sibling |
| `entrypoints/api/shared/bridges/enrichment_item_fields.py` (new) | Graph-backed `ItemFields` over `UpdateNode` |
| `enrichment/application/{review_item,apply_review,undo_review}.py` (new) | The three use cases |
| `enrichment/adapters/api/enrichment/{router,schemas}.py` (modify) | `POST /items/{id}/review`, `/apply`, `/undo` |
| `frontend/src/lib/review.ts`, `components/review-dialog.svelte`, `components/review-row.svelte` (new) | Screen and its logic |
| `frontend/src/lib/components/item-sources.svelte` (modify) | The Enrich button |

---

## Group 1: The core (backend)

### Task 1: Hashing, comparison and conversion

**Files:** create `shared_kernel/field_hash.py`, `shared_kernel/three_way.py`, `enrichment/domain/conversion.py`, `enrichment/domain/mapping.py`; tests `tests/shared_kernel/test_field_hash.py`, `tests/shared_kernel/test_three_way.py`, `tests/modules/enrichment/domain/test_conversion.py`, `test_mapping.py`.

**Interfaces:**
- Produces: `value_hash(value: object) -> str`; `FieldStatus` (`NEW`, `SAME`, `SOURCE_CHANGED`, `ITEM_EDITED`, `CONFLICT`); `compare(current: object, last_applied: str | None, incoming: object) -> FieldStatus`; `TargetKind` (`TEXT`, `LONGTEXT`, `NUMBER`, `PARTIAL_DATE`, `URL`, `TAGS`, `ORDERED_LIST`); `convert(value: object, target: TargetKind) -> object | None` (`None` means not convertible); `propose_target(source_field: str, fields: Mapping[str, TargetKind]) -> str | None`.

- [ ] Tests for `value_hash`: equal values give equal hashes whatever the dict order, differing values differ, a list is order sensitive, numbers and their string forms differ, and the digest is hex of fixed length.
- [ ] Tests for `compare`: empty current (`None`, `""`, `[]`) is `NEW`; equal to incoming is `SAME` (Review Focus 4); current equals the last applied hash and incoming differs is `SOURCE_CHANGED`; incoming equals last applied and current differs is `ITEM_EDITED`; both differ is `CONFLICT`; no last hash and a differing value is `CONFLICT`.
- [ ] Tests for `convert`, one row per rule in the spec: text and long text (string as is, number as digits, list joined with ", ", a dict or empty list is `None`), number (number, numeric string, never a bool), partial date (a four-digit year), URL (an http or https string), tags (list of non-blank strings, capped at 50 and each at 64 characters), ordered list (list of strings, capped at 200). A list over a cap is truncated for tags and ordered list, never an error (Review Focus 1).
- [ ] Tests for `propose_target`: `title` goes to `name`, `description` to `description`, `subjects` to `tags`; otherwise a type field with the same key, else the same label ignoring case and punctuation; a source field whose natural target cannot take it (for example a list into a number field) gets `None`.
- [ ] Run, watch fail, implement, run, pass. Lint, strict mypy.
- [ ] Commit; `gh stack add` the next branch.

---

## Group 2: Preview, apply, undo (backend)

### Task 2: The item port and the preview

**Files:** create `domain/review.py`, `ports/item_fields.py`, the in-memory adapter, the graph bridge, `application/review_item.py`; modify `domain/provider.py` (add `storage_allowed: bool = True`, `attribution: str | None = None` to `ProviderInfo`; the existing providers keep the defaults); modify the router, schemas, dependencies; tests beside each, plus the pins, isolation harness, schema lint and generated client.

**Interfaces:**
- Consumes: Task 1; `EnrichmentLink`, `ProviderRegistry`, `ItemTypes`, `kind_for_item`.
- Produces: `ItemFields.get(item_id, *, scope) -> ItemSnapshot | None` where `ItemSnapshot` holds `name`, `description`, `tags`, `attributes`, `version` (the item's `updated_at`) and `type_fields: dict[str, TargetKind]` (the type's live fields that can take a converted value; keys `name`, `description` and `tags` are the core targets, always present); `ItemFields.write(item_id, changes: ItemChanges, expected_version, actor) -> ItemSnapshot`; `ReviewRow` (source field, raw value, target or `None`, converted value, current value, `FieldStatus`, `ticked: bool`); `ReviewItem(query(item_id, provider, external_id | None)) -> Review` with `rows`, `attribution`, `version`, `can_apply`, `link`.

- [ ] Tests for the domain row building: a `NEW` or `SOURCE_CHANGED` row is ticked, `SAME` rows are marked unchanged, `ITEM_EDITED` and `CONFLICT` are not ticked; a mapping target the type no longer has is shown unmapped (Review Focus 6); a value that cannot convert has no target.
- [ ] Tests for `ReviewItem` with in-memory adapters: with a link it fetches by the stored id and does not search; with an `external_id` and no link it fetches that record (and does not link: linking stays its own action); the stored mapping is used before a proposal and a proposal fills what it leaves out; a provider that is off is `ProviderDisabledError`; a type not set up for the source is `SourceNotUsedError`; another person's item is `ItemNotFoundError`; a source with `storage_allowed=False` returns `can_apply` false; `ProviderUnavailableError` passes through; the item is never written.
- [ ] Write the bridge test against the in-memory graph (the existing graph in-memory repositories): `ItemFields.get` reports the type's field kinds from `x-menagerist.kind`, archived fields left out.
- [ ] Run, watch fail, implement, pass. Stance `Content(EnrichmentPermission.SOURCE_READ)`; route `POST /enrichment/items/{node_id}/review` (a `POST` because it asks an outside service). Update pins, isolation harness, schema lint (`ibm-resource-response-consistency` only if it fires), `poe dump-schema`, `poe generate-frontend-client`.
- [ ] Commit; next branch.

### Task 3: Apply and undo

**Files:** create `application/apply_review.py`, `application/undo_review.py`; modify `domain/enrichment_link.py` (add `apply_fields(external_id, hashes)` and `restore_fields(external_id, hashes, fetched_at)`), the router, schemas, dependencies; add an `ItemChangedError` (412) in the enrichment errors if the shared kernel has none to subclass (find how the existing 412 on `If-Match` is raised and reuse it); tests, pins, harness, schema lint, client, a DECISIONS entry.

**Interfaces:**
- Consumes: Task 2.
- Produces: `ApplyReview(command(item_id, provider, external_id, version, fields: list[AcceptedField(source_field, target)])) -> ApplyResult(item_version, applied_fields, undo: UndoToken)`; `UndoToken` (previous values per target, previous hashes, the link's previous external id and fetched time, and the version the apply produced); `UndoReview(command(item_id, provider, token, version)) -> item_version`.

- [ ] Tests for apply: only the ticked fields are written; tags are appended to existing tags without duplicates, other targets replace; the stored hashes for the applied fields are those of the converted values and unticked fields keep their old hash (Review Focus 3); the link is created if the item had none (an unlinked Enrich ends here), otherwise updated with the record's resolved id; a stale `version` writes nothing and raises the 412 error (Review Focus 2); a target the type lacks, or a value that no longer converts, is refused before any write; a source that is down, a record that is gone, or `storage_allowed=False` writes nothing (Review Focus 5); item write permission is checked (a guard that denies it refuses).
- [ ] Tests for the remembered mapping: the targets the person chose for the accepted fields are saved onto the source of the type that defines it (the parent's when the item's type inherits it), so the next preview starts from them; unticked fields' targets are saved too when the person changed them; undo leaves the mapping as it is.
- [ ] Tests for undo: it restores the replaced values (including removing the tags that were added) and the previous hashes and link state; it is refused when the item's version is not the one apply produced, and refused for a token from another item.
- [ ] Run, watch fail, implement, pass. Stances `Content(EnrichmentPermission.SOURCE_WRITE)`; routes `POST /enrichment/items/{node_id}/apply` and `/undo`; the item write permission is enforced by the bridge calling `UpdateNode`. Update the isolation harness (a seeded linked item), pins, schema lint, client.
- [ ] DECISIONS entry: server-side review, the status rules and defaults, tags appended, hashes of converted values, undo while the item is unchanged, storage-terms refusal.
- [ ] Commit; submit the group's PRs with real titles and bodies.

---

## Group 3: The screen (frontend)

### Task 4: The review dialog

**Files:** create `frontend/src/lib/review.ts`, `frontend/tests/review.test.ts`, `components/review-dialog.svelte`, `components/review-row.svelte`.

**Interfaces:**
- Consumes: the generated `reviewItem`, `applyReview`, `undoReview` functions and types.
- Produces: `defaultTicks(rows)`, `acceptAllEmpty(rows, ticks)`, `setTarget(rows, field, target)`, `applyBody(review, ticks, targets)`, `summary(rows, ticks)` (the count on the Apply button), `statusWords(status)`, and `ReviewDialog` (props `open`, `item`, `source`, `onOpenChange`, `onApplied`).

- [ ] Vitest tests first: defaults tick exactly the `new` and `source_changed` rows; accept all empty ticks every row whose current value is empty and leaves others as they are; changing a target to none unticks the row; the apply body carries only ticked rows with their targets and the version; `summary` counts ticked rows; `statusWords` never shows an internal name ("source_changed" reads "The source has a newer value", "conflict" reads "You and the source both changed this").
- [ ] Implement the logic, then the dialog: the sheet on a phone and a large dialog on desktop (the `ResponsiveDialog`), the source and attribution line, the match with Change match, a table on desktop and one card per field on mobile, a native select for each target, Accept all empty, Cancel and Apply (N). A 412 reloads the review and says why; a source error shows the existing calm message and leaves the item alone. After Apply, a toast with Undo calls undo and reloads the item.
- [ ] `poe test-frontend`, `poe lint-frontend`, `poe typecheck-frontend`; screenshots (desktop and phone, with a conflict row) from the temporary Playwright spec, attached to the PR.
- [ ] Commit; next branch.

### Task 5: Enrich on the Sources card

**Files:** modify `components/item-sources.svelte`, `frontend/DESIGN_GUIDELINES.md` (the Sources paragraph), `docs/DECISIONS.md` if the unlinked flow needs a line.

- [ ] A linked source shows Enrich (`WandSparkles`, label "Enrich from Open Library") beside Unlink and opens the review straight away. An unlinked source shows Link and Enrich; Enrich opens the existing search dialog and, on choosing a record, goes to the review for that record without linking first (the apply links it, per Task 3). Logic additions (which buttons a source shows) go in `item-sources.ts` with a Vitest test first.
- [ ] After a successful apply the card shows the matched state and the item page refreshes its fields.
- [ ] Lint, typecheck, tests; screenshots; update #359, #358 and the epic checklist.
- [ ] Commit; submit with a real title and body.

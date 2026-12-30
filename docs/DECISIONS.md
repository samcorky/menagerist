# Technical Decisions

Significant architectural choices and their rationale. Entries are added when a decision is made and updated when circumstances change. For the overall system structure, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Hexagonal architecture with a strict dependency rule

**Decision:** The backend uses hexagonal (ports and adapters) architecture. The enforced dependency direction is `entrypoints → adapters → application → domain`. Domain has zero framework imports; application depends only on port Protocols it defines itself.

**Rationale:** Keeps business logic testable without running a web server or database. Domain entities and use cases can be instantiated with no infrastructure. The dependency rule is not convention - it is checked at CI time by `archunitpython` tests in `backend/tests/architecture/`.

**Tradeoff:** More boilerplate per bounded context than a flat structure. The test-speed and design-clarity benefits are judged to compound as the codebase grows.

---

## Vertical slices by bounded context, not horizontal layers

**Decision:** Code is organised as `modules/<context>/` (domain, application, ports, adapters), not as repo-wide `models/`, `services/`, `routers/` directories.

**Rationale:** Horizontal organisation couples every feature to every other feature at the import level. Vertical slices keep a module's internals self-contained - adding a bounded context does not require touching every layer. The organising question is "what domain concept is this about?", not "what kind of code is this?".

---

## UUID7 primary keys

**Decision:** Every entity primary key is a `uuid7` generated in the domain layer at construction time.

**Rationale:** UUID7 is time-ordered, so it supports keyset pagination (`after: UUID | None, limit: int`) without a separate sort column. Generated in the domain layer so IDs are consistent across persistence implementations and testable without a database.

---

## In-memory adapters as first-class citizens

**Decision:** Every port ships an in-memory implementation alongside its SQLAlchemy implementation as a sibling file in `adapters/persistence/`. Application-layer and router tests wire the in-memory adapter directly.

**Rationale:** Mock-based tests can pass while the real adapter is broken - this has happened once where mock/prod divergence masked a broken migration. In-memory adapters satisfy the same port Protocol as the real adapter, so tests exercise the actual contract. They also keep the unit test loop near-instant.

**Tradeoff:** Two implementations per port. In-memory implementations are typically trivial (an in-memory dict or list) and the test-correctness and speed benefits are worth it.

---

## Timestamps set in the domain layer

**Decision:** Entity `created_at` and `updated_at` are set in domain methods via `datetime.now(UTC)`, not via SQLAlchemy `server_default` or `onupdate`.

**Rationale:** Timestamping is domain behaviour, not a database side effect. Setting it in domain methods makes it testable with `freezegun`/`time-machine` without a live database, and ensures it behaves consistently across persistence backends.

---

## Shared `UnitOfWork` Protocol, not per-module subclasses

**Decision:** `shared_kernel/unit_of_work.py` defines `UnitOfWork[TRepos]` once. Two concrete implementations exist (`SqlAlchemySessionUnitOfWork` in `platform/`, `InMemoryUnitOfWork` in `shared_kernel/`), written once and reused by every module. A module contributes only a `Repos` dataclass and two one-line factory functions.

**Rationale:** A per-module UoW subclass repeats session lifecycle code (begin/rollback/close/commit) N times. A single central UoW listing all modules' repos was rejected - it couples modules to each other and implies transactions spanning bounded contexts, which DDD treats as the wrong boundary.

---

## CQRS as a typing convention, not a bus

_(The base classes changed on 2026-10-22: see "Declared access stances behind one guard" at the end.)_

**Decision:** `shared_kernel/cqrs.py` defines `CommandHandler[TCommand, TResult]` and `QueryHandler[TQuery, TResult]` Protocols. Every use case implements one. Routers call use cases directly - there is no mediator, dispatcher, or pipeline.

**Rationale:** The pattern enforces a consistent shape for every use case and makes `mypy --strict` verify it. A bus with pipeline behaviors would give a single seam for cross-cutting concerns, but nothing currently requires that uniformity enforced. Adding a bus later is possible - the typed-handler convention is a prerequisite and is already in place.

---

## Static SPA, not server-side rendering

**Decision:** The SvelteKit frontend uses the static adapter. No `+page.server.ts`. Data is fetched client-side inside components.

**Rationale:** Menagerist is a self-hosted personal app, not a public-facing site requiring SEO or SSR performance. A static build simplifies deployment (the backend serves the built files directly - see "Single-image deployment" below), eliminates a Node.js runtime from the production image, and makes the Docker setup self-contained. First-load skeleton states are an acceptable tradeoff.

---

## Single Alembic environment for all modules

**Decision:** One `alembic/versions/` directory for the entire backend, not one per bounded context.

**Rationale:** All bounded contexts share a single PostgreSQL schema in v1. A multi-environment Alembic setup would add complexity (ordering, inter-module dependency chains) with no benefit at this scale. If contexts are ever split into separate services, the migration history can be partitioned at that point.

---

## AllowAll authorization adapter in v1

**Superseded (2026-10-10)** by [Accounts and private ownership (multi-user Stage 1)](#accounts-and-private-ownership-multi-user-stage-1): `RoleAuthorizationAdapter` and a real `get_current_actor` replaced it. Kept for history.

**Decision:** The v1 `AuthorizationPort` implementation always permits every action. Routes depend on `get_current_actor` and use cases take `actor` in `handle()`, but no checks are enforced.

**Rationale:** The wiring exists so that when the `identity` module lands, only the composition root changes - no route or use case signatures need updating. The app is single-user and self-hosted in v1; multi-user support is a later roadmap item. Building real authorization before identity exists would require faking it in ways that add coupling.

---

## Pluggable field-type registry (frontend)

**Decision:** The schema editor and attributes editor dispatch to field types via a registry (`field-types/registry.ts`) rather than switch/case blocks. Each type registers a `FieldTypeDescriptor` with `toSchema`, `fromSchema`, optional `EditorExtras`, `InputWidget`, and optional `ViewWidget`. New types are added by creating a descriptor file and one import line in `index.ts`.

**Rationale:** A switch/case or `if`/`else if` chain in the editor components couples every field type to every component that renders them. The registry inverts that: each type owns its own rendering and serialisation logic, and the components are unaware of what types exist. `descriptorForProp` uses registration order as precedence - most-specific matchers (date, longtext, choice) register before the `text` fallback, so no descriptor needs to guard against other descriptors winning first.

**Tradeoff:** Registration order is load-order dependent. The `index.ts` file is the canonical ordering point - it must be read before adding a new type. A misplaced import (e.g. `text` before `date`) silently causes `date` fields to render as plain text inputs.

**Backend alignment:** All built-in field types use standard JSON Schema keywords (`type`, `format`, `enum`, `properties`, `items`). The backend validates with `jsonschema[format-nongpl]` which covers all standard `format` strings. A new type only needs backend code if it introduces a non-standard `format` string - see [field-types.md](field-types.md).

---

## CalVer with a `0.` pre-stable prefix

**Decision:** Version scheme is `0.YYYY.MM.PATCH` until the data model and API stabilise, then `YYYY.MM.PATCH`.

**Rationale:** CalVer communicates the release date naturally for a personal app without semantic versioning overhead. The `0.` prefix signals pre-stable - breaking migrations and API changes are expected - without requiring a formal major-version bump. Dropping the `0.` is the public signal that the schema and API are stable.

**When it is dropped:** removing `stable = false` from `[tool.calver-scm]` in `backend/pyproject.toml` makes every `v0.2026.*` tag invalid, and `calver-scm tags` and `next-tag` ignore them. To find the newest release across that change, run `git tag -l 'v*' | calver-scm sort --tag --reverse --skip-other-stability | head -1` in `backend/`. It leaves out the tags that only fail on the `0.` prefix, and those always sort below the stable ones. The `v*` filter matters because `sort` fails on any other invalid tag, such as `archive/initial-implementation`.

---

## Unrecognised schema properties round-trip as an `opaque` field kind (frontend)

**Decision:** A property no field-type descriptor matches (for example `format: 'email'`, or an enum sub-property of a group) becomes an `opaque` field carrying the original property in `raw`. Its `toSchema` returns the raw property with only the title updated. `opaque` is not user-selectable, and the editors show a "custom" badge instead of a kind dropdown.

**Rationale:** Falling back to `text` silently dropped keywords such as `format` on the next save. Keeping the raw property makes open-edit-save lossless for schemas written through the API.

**Related:** an untouched boolean cell in a group row saves as `false`, because a checkbox has no unset state; blank number, date and choice cells are omitted, while blank text stays `''`.

---

## One `x-menagerist` namespace for non-validation schema metadata

**Decision:** Layout, advisory `required`, an explicit field `kind`, display hints and archived flags live under a single `x-menagerist` member (root and per property), read and written through one accessor module per side (`schema-meta.ts`, `schema_meta.py`). `x-multiline`, `x-layout` and the root `required` array are replaced with no migration and no legacy reader. The backend strips the root `required` array and archived properties before validating attributes.

**Rationale:** Flat vendor keywords scattered metadata across the schema, made a field's identity depend on guessing from its shape, and had no version marker. One namespace with an explicit `kind` gives a direct registry lookup, a place to version the format, and a clear test: removing `x-menagerist` must not change validity (apart from the two advisory exceptions above, which enforce that `required` never blocks a save).

**Tradeoff:** Item types saved in the old format lose their layout, long-text rendering and required markers until they are re-saved. Accepted: no stored attribute data is affected and the app has no external users yet.

---

## Field keys are the slug of the title at creation, then immutable

**Decision:** A new field's key is the ASCII slug of its title (underscores, at most 40 characters, `field` when nothing usable remains), made unique with `_2`, `_3` against every existing key including archived fields (case-insensitive) and names inherited from `Object.prototype`. The key follows the title only until the schema is saved; from then on renaming the label never changes it. Group sub-fields use the same rule within their group. Existing UUID keys keep working, and a schema may mix both.

**Rationale:** Readable attribute keys make the API, exports and search context understandable without the schema, while immutability keeps the guarantees UUIDs gave: renaming a label never touches stored data and references by key (layout, `required`) stay valid. Names such as `constructor` are avoided because `in` and index lookups on `properties` would otherwise find inherited members.

**Tradeoffs:** A key can drift from its label after a rename. Re-adding a same-titled field can reattach orphaned data, which is accepted. There is no "Change key" action in v1, and the key is never shown in the UI. Warning when a new key matches an existing custom detail name is deferred to the per-item custom fields work.

---

## Rating is a constrained number matched by an explicit kind

**Decision:** A rating is stored as a JSON number with `minimum: 1`, `maximum: 5` and `multipleOf: 1`, and `x-menagerist.kind: "rating"`. The descriptor only matches an explicit kind. An unset rating is omitted, and clicking the current star clears it. It can be a group sub-field.

**Rationale:** A constrained number needs no backend code, and both validators enforce the range. Matching on the explicit kind removes the registration-order dependency on `number` (they share `type: 'number'`), so a plain number with the same constraints is never captured.

**Tradeoff:** The star count is fixed at 5 until display options (WI-11) make it configurable.

---

## `required` is advisory and never reaches a validator

**Decision:** Required fields are stored in `x-menagerist.required` and shown with an asterisk only. The schema editor never writes a standard `required` array, and both validators (backend `validate_attributes`, client-side attributes editor) validate a copy of the schema with any root `required` removed, so a schema authored through the API cannot make required block a save.

**Rationale:** Design guideline §16a: required expresses what the collector considers a complete record, not a constraint the app enforces. Before this, adding a required field made every existing item of that type fail its next save, even when the user had not touched the field.

**Tradeoff:** A malformed value still fails validation; only a missing value is tolerated. The "missing information" summary (§18) is a separate feature.

---

## Updates validate only the attributes that changed

**Decision:** `UpdateNode` and `UpdateEdge` pass the stored attributes as `previous` to `validate_attributes`, which drops errors under any top-level key whose value is unchanged. Errors against the whole object are always kept, and create paths keep full validation. Values are compared as canonical JSON, so `1`, `1.0` and `true` count as different.

**Rationale:** The UI sends the whole attributes dict on every save, and editing a type's schema never touches existing items. Without this, tightening a schema (a removed choice option, a changed field kind, a new constraint) made an item unsaveable even when the user edited an unrelated field.

**Tradeoff:** A stale invalid value stays in the data until someone edits it. Editing it to another invalid value is still rejected. Comparison is per top-level key, so a change anywhere inside a group re-validates the whole group.

---

## Removing a saved field archives it

**Decision:** In the schema editor, removing a field that has been saved sets `x-menagerist.archived: true` instead of deleting the property. The property stays in `properties`, leaves the layout and `required`, and appears under "Removed fields" with a Restore action. Fields added in the current editing session are removed outright. Archived fields are skipped by `normalise()`, hidden from the attributes editor and from "Additional details", and ignored by both validators. Removing is reversible with a 5-second Undo toast, with no confirmation dialog. Permanently deleting a field's data is a separate, confirmed action (purge).

**Rationale:** Stored item data lives in JSONB and is not touched when a type changes, so deleting a property used to leave orphaned values that resurfaced under raw keys. Archiving keeps the data, makes removal safely undoable (guidelines §14) and lets a restored field show its old values again.

**Tradeoff:** A restored field returns at the end of the layout, not its old position (open question). Archived keys stay reserved, so a new field with the same title gets a `_2` suffix.

---

## Purging a field's data: usage counts and a paged, per-item purge

**Decision:** `GET /node-type/{id}/attribute/{key}/usage` and `DELETE /node-type/{id}/attribute/{key}` (and the same under `/edge-type`) count and permanently remove an attribute key across every item (or connection) of a type. New repository methods `count_with_attribute` and `list_with_attribute` use the JSONB `?` operator. The purge pages through the holders, removes the key from each and saves it through the unit of work, so `updated_at` and therefore the ETag change and a client holding a stale copy gets a 412. In the schema editor the action sits on archived fields as "Delete data permanently", behind a confirmation that repeats the count.

**Rationale:** Archiving keeps data (WI-8), so there has to be an explicit way to get rid of it. Saving each item rather than one bulk `UPDATE` keeps ETags honest, at the cost of speed on very large types (page size 100). Dedicated repository methods were chosen over extending `list` and `count`, which the attribute-search work also changes.

**Tradeoff:** No permission check for now, consistent with the other graph use cases: destructive commands such as the purge should check permissions once an authorisation model exists (`AuthorisedCommandHandler`, `AuthorizationPort` and `AllowAllAuthorizationAdapter` are ready). No events are emitted, because there is no publisher or outbox yet. The purge takes effect immediately on the server while the property is only removed from the schema when the form is saved. Keys containing `/` cannot be addressed by these routes.

---

## Saved fields may only change kind towards more permissive kinds

**Decision:** A field loaded from a saved schema can switch to a kind allowed by a central matrix (`field-types/kind-changes.ts`): text and longtext swap; number, boolean, date and choice become text or longtext; number and rating swap (with a warning that values outside 1 to 5 will error when edited). Everything else, including anything to or from a group, goes through "Replace" (archive the old field, add a new one). Fields added this session can be any kind. Switching kind drops `display` and `config`. Removing a choice option that stored values use shows a count but never blocks; those values are shown as "(no longer an option)" in the form. The usage endpoints take an optional `?value=` (exact string match, JSONB containment).

**Rationale:** Values are stored untyped in JSONB. Widening to text heals itself on the next save, while narrowing would reject or misread existing data. Because updates only validate changed values (WI-7), leftover values never block saving.

**Tradeoff:** The matrix is code, not per-descriptor, so a new kind needs an entry (unknown kinds may only keep themselves). Converting text to choice is only possible through a future suggestion that builds the options from existing values.

---

## Presentation variants are per-field "Show as" settings, not separate kinds

**Decision:** A field type declares `displayOptions` on its descriptor and the schema editor renders a dropdown for each. A style is stored as `x-menagerist.display` (unset means the type's default); the rating star count is editor state that maps to the standard `maximum` keyword. Widgets read the style from the property they receive, so stored values and validation never depend on it. First users: boolean (switch by default, checkbox, Yes/No buttons), choice (dropdown by default, radio buttons, chips) and rating (3, 5 or 10 stars). Yes/No buttons and chips can be cleared, so a top-level boolean saved as "not recorded" is now omitted rather than stored as `false`.

**Rationale:** One kind per stored data shape keeps the kind picker short and avoids competing shape matches; presentation is a setting on the field. Following the design guidelines, a boolean now defaults to a switch (it was a checkbox), which changes how existing boolean fields look until a type picks "Checkbox".

**Tradeoff:** Group sub-fields have no "Show as" control yet; they render with each type's default.

---

## Text constraints are generated anchored patterns, worded from the pattern

**Decision:** A text field's "Starts with" and "Ends with" rules are stored as standard JSON Schema: one anchored `pattern`, or an `allOf` of two for both, never a single combined regex. The pattern is the only stored copy: `text/constraints.ts` writes it and reads back exactly those forms; any other `pattern` or `allOf` is carried through unchanged as a "custom" rule. Users never type a regex. The API now returns `keyword` and `value` with every attribute validation error, and the client words a failed `pattern` (`Must start with "cover-"`) from the pattern itself, for its own and the server's errors. Client errors show once a field loses focus; the empty value of a constrained optional text field is omitted rather than sent as `''`.

**Rationale:** Constraints affect validity, so they are standard keywords (the `x-menagerist` principle). Patterns built from escaped literals, `^` and `$` behave the same in Python `re` and JavaScript's `u`-flag RegExp, which a shared fixture (`shared/contracts/regex-conformance.json`) checks in both suites. Two anchored halves keep `a` valid for `^a` plus `a$` and let each half say which part failed. Free-form regex was left out: the two dialects differ (lookbehind, named groups, `\d`), and a user pattern would run unbounded in Python `re` (ReDoS).

**Tradeoff:** Case-sensitive only. Python's `$` also matches before a trailing newline where JavaScript's does not; form values are single-line, so this is accepted. A pattern JavaScript rejects (only possible through the API) makes the browser validator skip all pattern rules and note it; the server still enforces them. A warning with the number of items a new constraint would fail is not built (it needs a pattern-evaluating query); stale values never block other edits (changed-keys validation).

---

## Card highlights are one display-only list per item type

**Decision:** An item type chooses up to three fields to show on its cards, stored as an ordered list at the schema root: `x-menagerist.highlights.card: [{ "key": "director" }]`. It changes presentation only: not search, validation, layout or storage. One shared renderer (`node-summary.svelte`, fed by `summaryItems` in `lib/highlights.ts`) serves every surface, and the number of values per surface is one constant table: grid card 2, list card 3, connection picker 1, connection row 2. Each field type declares `highlightable` (text, number, yes/no, date, choice and rating; not long text, table or custom) and may supply a compact `SummaryWidget` or a `formatSummary` (date). `normaliseHighlights` drops dangling, archived, non-highlightable and duplicate keys and anything past three, both when loading and when the editor saves. The backend only checks the list's shape on save (`check_meta_shape`): at most three unique entries, each naming an existing, non-archived property.

**Rationale:** Highlights belong to the type, so every user and item of a type sees the same cards. Deriving the picker and connection rows from the same list avoids per-surface configuration until someone needs it, and keeping the cover and title dominant (guidelines §3.2) explains the lower grid count. Empty values are skipped rather than shown as blanks. Ranks live on the editor field, so reordering survives edits to the field and fields whose key is still pending.

**Tradeoff:** A field that stops being highlightable (its kind changes, or it is archived) silently leaves the list. Other highlight lists, such as the connection details planned for relationship types, are preserved but not validated yet. There is no live card preview in the editor (deferred).

---

## Search reads every text and number value in an item's details

**Decision:** `q` on the item list matches the name, the description and any string or number anywhere inside `attributes` (including table cells and details the type does not define), case-insensitively, as a substring. It never matches field names, booleans or nulls. Per item type it skips archived fields, fields with `x-menagerist.search: false`, and ratings (`search_excluded_keys` in `schema_meta.py`; the frontend descriptors carry `searchable: false` for rating and yes/no). Untyped items are scanned in full. The repository `list` and `count` take an optional `attribute_search_exclusions` (type slug to keys); `ListNodes` builds it from all item types when `q` is set. The query walks the values with `jsonb_path_query` and one clause per type that has exclusions; keys and the pattern are bind parameters. `%`, `_` and the escape character in `q` are now escaped, for the name and description match too. The API is unchanged apart from the description of `q`. The cards show "Matched in Director: Ridley Scott" when the match is not in the name or description (`matchContext`).

**Rationale:** Highlights (WI-16) are display only, so what can be found must not depend on what is shown on a card. Excluding archived fields stops an item matching on a value the user can no longer see. Scanning at query time needs no index to keep in step with schema changes; a maintained search column can replace it later without changing the port.

**Tradeoff:** The scan is sequential, so very large collections may need an index (not measured yet). Results stay in id order, not by relevance. Tags are not searched. The set of non-searchable kinds is a constant on both sides (`NON_SEARCHABLE_KINDS`, `searchable: false`) and must be kept in step. There is no editor control for `search: false` yet.

---

## Per-item details keep their type, order and name rules; only name problems block saving

**Decision:** "Add detail" stays a loose key in `attributes` with the name as the key (a stopgap until the WI-19d overlay). It is made safe: names are trimmed; a blank name with a value, a duplicate name (ignoring case and spaces) and a name equal to any field of the type (removed fields included, ignoring case) are shown as inline errors and disable Save on the item forms. New details can be Text, Number or Yes/No; numbers and yes/no values keep their JSON type, and values the form cannot edit (null, nested values, lists) show read-only as compact JSON and are written back unchanged (rows keep the original in `raw`, `attributesToRows` no longer stringifies). Details are listed alphabetically, ignoring case, because the database does not keep key order. Limits: names up to 100 characters and 50 details per item, applied to details only. The server enforces them for new or changed details in `CreateNode` and `UpdateNode` (`check_custom_details`): a name already stored, or an item already over the limit, does not block other edits.

**Rationale:** Two rows with the same name silently overwrote each other (`Object.fromEntries`) and stringified values corrupted data set through the API, so these problems have to stop the save rather than warn. The guard lives in the application layer, not in `Node`: the domain cannot see which keys the schema defines, and its invariants also run when nodes are loaded from the database, so a limit there would make existing nodes unloadable.

**Tradeoff:** This is an exception to "client-side errors never block Save" (WI-6): only detail-name problems block, because otherwise data is lost silently. Limits are constants (proposals from the spec), not settings. Edge types have no custom details. Details still cannot be highlighted, and the type choice is limited to three types until the overlay lands.

---

## Connections show and edit their own details through a second highlight list

**Decision:** A relationship type's schema gets `x-menagerist.highlights.connection` (at most 2 fields, same rules as the card list: eligible kinds, unique, existing and not archived; the backend checks the shape in `check_meta_shape`). Connection rows on the item page show three single lines: the relationship label, the other item with its own card highlights, and the connection's highlighted details, using the same `node-summary` component with `surface="connection"`. Tapping "Edit connection" opens a sheet that reuses `attributes-editor` over the relationship type's schema and saves with `PATCH /edge/{id}` and its ETag. Removing a connection no longer asks to confirm: it removes at once with a 5-second Undo that re-creates the connection. The relationship type editor gets the same "Show on connection" pin as item types, capped at 2. No backend behaviour changed apart from the shape check.

**Rationale:** The backend already stored, validated and returned connection details; only the UI was missing. Reusing the highlight list, summary component, attribute editor and detail rules keeps one mental model for items and connections (guidelines §16a, §16b, §17), and Undo replaces confirmation for a reversible action (§14).

**Tradeoff:** Undo re-creates the connection, so its id and timestamps change. A row shows both the other item's highlights and the connection's own (open question 51). Adding several connections at once (WI-22b) and typed per-connection extras beyond the type's fields are not built.

---

## A nullable `extra_schema` overlay gives nodes per-item typed fields

**Decision:** Nodes gain a nullable `extra_schema` column (v1: nodes only, not edges), in the same JSON Schema shape as a node type's `attributes_schema` (properties with `x-menagerist`, a `version`, `required`, `layout`). `application/schema_meta.merge_attribute_schemas(type_schema, extra_schema)` combines both into one schema for validation: properties from each side, `required` and `layout` concatenated (type first), and `highlights` left type-only (never merged). `CreateNode`/`UpdateNode` check a given `extra_schema`'s own JSON Schema validity and `x-menagerist` shape (`check_schema_definition`, shared with the node-type and edge-type use cases), then validate `attributes` and check custom-detail limits against the merged schema instead of the type schema alone. A key defined by both schemas is rejected as `InvalidSchemaError`, including a key that is only archived on the type (its slot stays reserved). `extra_schema` follows the existing "`None` on update means unchanged" convention (there is no way to clear it yet, matching `attributes_schema` on a node type).

**Rationale:** Reuses the existing field-type registry, editor components, validation and search unchanged for per-item fields, instead of a parallel typed-field system. `backend-surface.md` scopes WI-19d to "a column and API fields, not a port" - this session is that plumbing. The frontend UI to add typed per-item fields (WI-18b/18c) is separate and builds on this.

**Tradeoff:** No item-page UI yet to create or edit `extra_schema` entries directly; only the API surface exists. WI-17 attribute search does not yet exclude non-searchable overlay fields (for example a per-item rating) the way it does for type fields, since exclusions are computed per type, not per node - left for later. No migration path to remove per-item fields beyond archiving them inside `extra_schema` itself, same as a type schema.

---

## Reusable field and list presets: copy-on-apply with provenance

**Decision:** A new `presets` backend module (own hexagonal layers, no dependency on `graph`) stores saved fields, field groups (`field_set`, "field group" in the UI) and lists (`choice_list`) as `{kind, label, description, definition, version, builtin}`, soft-deletable, with a definition-shape check per kind (`application/preset_definitions.py`). Applying a preset **copies** its definition into the target schema with a fresh key (WI-20) and records `x-menagerist.origin: {preset, version}` on the property; provenance is metadata only and never affects validation. Editing a preset's `definition` bumps `version`, so a copy showing an older version can offer "update available". `field` (a single field, "Save for reuse" from a schema-editor field) and `choice_list` (a set of options, "Save these options as a list" / "Use a saved list" on a choice field, with "Update options" reusing the WI-9/10 in-use warning) are wired up this session; `field_set` is stored and validated but has no save/apply UI yet.

**Rationale:** Copy-on-apply keeps every node type's schema a standalone JSON Schema both validators already understand, so deleting a preset never breaks a type that used it - the alternative, a live link, is parked as a v2 idea (`SyncChoiceList`). The `group` field kind's UI label changes to "Table" (code name unchanged) to free "Field group" for the new reusable-set concept.

**Tradeoff:** No UI yet for saved fields from a custom detail, for field groups (save/apply as a labelled section), for per-item application (needs the WI-19d overlay's own editor), or for packs/import-export/built-ins (WI-19c). These are separate, later items.

---

## Multi-add uses a single `CreateEdges` batch command

**Decision:** `POST /edge/batch` (`CreateEdgesCommand`/`CreateEdges`) connects one source to several targets of the same relationship type in one transaction, sharing the same attributes across every new connection. A target already connected by an edge of that type (in either direction) is skipped, not duplicated, using the same `list_for_node` paging the purge use cases already use. The item page's "Connect item" form becomes a multi-select; on success it shows a count (created, and skipped if any) with a 5-second Undo that deletes the created edges individually.

**Rationale:** The spec calls this out explicitly as structural over convention: N client calls to `POST /edge` would not be atomic and could leave a half-connected state on a partial failure, whereas the batch command commits once. Reusing `list_for_node` for the duplicate check avoids a new repository method.

**Tradeoff:** Undo removes the created edges one at a time (no batch delete exists), best-effort. Creating new items inline from the picker (typing a name that doesn't match anything) is not implemented; only existing items can be selected.

---

## Rank-based matching for kind-less properties (WI-12)

**Decision:** `FieldTypeDescriptor` gained an optional `rank?: (prop) => number`. `descriptorForProp` now picks the highest-ranked descriptor whose `fromSchema` matches an unkinded (API-authored) property, defaulting unranked matches to `1`; ties fall back to registration order. An explicit `x-menagerist.kind` is unaffected - it was, and remains, a direct lookup.

**Rationale:** Correctness no longer depends on import order in `field-types/index.ts`. No current built-in kind actually needs a non-default rank: every scalar's `fromSchema` already excludes the shapes the others claim (checked directly - `text` excludes `format`/`enum`, `date`/`choice` require them, `rating`/`longtext` only ever match an explicit `kind`), so this is infrastructure for the overlapping kinds the spec anticipates (multi-choice, partial date, identifier, URL/email), not a fix for a live bug.

**Tradeoff:** None beyond the small added surface on the descriptor type.

---

## Required-field marker is neutral, not red

**Decision:** In the attributes editor, a required field's asterisk is `text-muted-foreground`, not `text-destructive`. When the field is currently empty, the asterisk is replaced by a small "Recommended" text hint instead. Neither ever blocks saving.

**Rationale:** Required is advisory only (WI-6, guidelines §16a); a red asterisk reads as a validation error even though nothing is actually being validated. Implements open question 58 (owner decision, 2026-09-21), which had been recorded but not yet built.

---

## A table (group) field's column order is stored explicitly

**Decision:** A `group` property's own metadata gains a `columns` member: an ordered array of its sub-property keys, written by `toSchema` from the in-memory sub-field order and read by `fromSchema`, `GroupInput.svelte` and `GroupView.svelte` via a shared `orderedColumns(prop)` helper (`field-types/group/columns.ts`). A property with no `columns` (saved before this fix, or authored through the API) falls back to `Object.entries` order. The backend's `check_meta_shape` validates `columns` is an array of strings, alongside the other property metadata members.

**Rationale:** Verified directly against Postgres: nested JSONB object keys are not stored in insertion order (`{zeta_field, region, a_long_custom_name, aa, k1}` came back as `{aa, k1, region, zeta_field, a_long_custom_name}`), the same reordering WI-18a already found for loose attribute keys. A table field's columns were derived from `Object.entries(prop.items.properties)` with no explicit order recorded anywhere, unlike top-level fields (`x-menagerist.layout`), so a table's column order silently scrambled after any save and reload.

**Tradeoff:** Existing table fields saved before this fix keep their JSONB-scrambled order until re-saved from the schema editor - the same no-migration pattern as every other `x-menagerist` addition.

---

## Quantity field kind, and a general object-valued field fix

**Decision:** A new `quantity` kind stores `{value: number, unit: string}` (e.g. "180 g"), matched only by its explicit `x-menagerist.kind` (shape alone isn't distinctive). Not a group sub-field in v1 - a table cell is a plain string, not an object, so nesting needs a second follow-up. Getting there required widening `AttributeRow.value` to `string | GroupRow[] | GroupRow` and giving `attributesToRows` an optional `schema` argument: a key the schema defines as `type: 'object'` now hydrates as an editable flat row instead of falling into the generic read-only-JSON branch; `rowsToAttributes` gained the matching write-back branch. A composite sub-value follows the same blank-handling as a group cell (a blank number/date/enum sub-value is omitted, a blank text sub-value like `unit` is kept); the whole field is omitted only when every raw sub-value was blank to begin with.

**Rationale:** This is exactly the prerequisite the candidate `location` kind was already waiting on (`further-field-types.md`), so quantity unblocks it too. Matching only the explicit kind avoids a future kind colliding on the same `type: 'object'` shape.

**Tradeoff:** Group column reordering (WI-23) landed alongside this: `GroupExtras.svelte` gained up/down buttons per sub-field, using the `x-menagerist.columns` order the group column-order fix already writes - no further storage change needed.

---

## Per-item custom fields moved from a loose, untyped stopgap to the typed `extra_schema` overlay

**Decision:** "Add detail" (WI-18a's Text/Number/Yes-No loose-key stopgap) is retired, not deprecated - deleted (`lib/attribute-rows.ts`'s `extra`/`newDetailRow`, `lib/custom-details.ts`, `application/custom_details.py`, all gone). Per-item extras are now typed fields in the node's `extra_schema` overlay (WI-19d), created through the same Name + Kind flow the schema editor uses (`FieldKindRow.svelte`, extracted from `schema-editor.svelte`'s field-creation row), for both typed and untyped nodes. WI-18c (adopt-across-items, `ListNodeTypeCustomAttributes`/`AdoptNodeTypeCustomAttribute`) is dropped entirely - there is no loose-key data left to adopt. Edges also lose ad-hoc fields (the overlay is nodes-only in v1); a connection can only use fields its relationship type's schema defines.

**Promotion:** WI-18b becomes `PromoteExtraSchemaField` (`application/promote_extra_schema_field.py`) - a pure move of a property from a node's overlay onto its item type's schema, in one transaction via `JoinedUnitOfWork` (composing `UpdateNodeType` and `UpdateNode`, the same pattern `upload_and_attach_media.py` uses). No value coercion is needed, since the value already satisfied the property's schema as an overlay field.

**Rationale:** The stopgap could not support constrained or typed kinds (rating, date, choice, quantity, table, constrained text) without duplicating validation logic the registry and backend schema validation already own - exactly the gap `decisions.md` already flagged it as ("a stopgap"). Since this is a pre-release application with no real user data, there was nothing to migrate, so the simpler, architecturally-correct path (typed overlay everywhere) was taken directly instead of building a bridge from the old model.

**Found along the way:** `UpdateNodeCommand.extra_schema=None` means "leave unchanged" (the same convention as `attributes_schema` on a node type), so a node's overlay can never actually be cleared to empty by sending `null` - both `PromoteExtraSchemaField` and `attributes-editor.svelte`'s "remove the last overlay field" path always write a real `{"properties": {}}` object instead, never `null`, so the clearing write actually takes effect. This is a latent, pre-existing gap in the `None`-means-unchanged convention itself (not something this change introduced), worth a proper fix (e.g. a sentinel) if a future session needs to clear other optional fields on this command the same way.

**Tradeoff:** No label-length cap on overlay fields (only a schema field's ordinary `title`, unlike the old 100-character detail-name limit) - an intentional asymmetry removed, since the key is now slug-generated (WI-20), not the label itself. The 50-fields-per-item count limit carries over (`MAX_EXTRA_SCHEMA_FIELDS`).

---

## Rating colour is a per-field display option; kind changes that drop a highlight now say so

**Decision:** Rating gained a second display option, `display: 'amber' | 'accent'` (default `amber`), read by `RatingInput`/`RatingView`/`RatingSummary` via a shared `filledStarClass(prop)` helper (`field-types/rating/colour.ts`). Closes open question 6 (was undecided between a fixed colour and the theme accent - the owner wants amber to stay the default but be overridable per field).

Separately, `schema-editor.svelte`'s `handleFieldRowChange` now toasts ("No longer shown on cards" / "...on connections", matching whichever `highlightList` the editor is in) when a kind change makes a currently-highlighted field non-highlightable, instead of dropping the pin silently. Closes open question 65.

**Rationale:** Both were small, low-risk additions to existing mechanisms (the generic `displayOptions`/`meta.display` plumbing already used by boolean and choice; the existing toast pattern already used elsewhere in the same file for archive/remove/purge actions) rather than new UI surface.

---

## Field-row icon crowding, invalid-field styling, and overlay-field distinction (open questions 73, 74, 75)

**Decision (73, revised same session):** an earlier pass in this session closed 73 as "keep everything always-visible" (no precedent for an alternative existed yet). The owner overruled that as too cluttered and asked for a proper overflow control that works well on mobile. Landed: pin/highlight and remove stay standalone (most frequent actions); "Replace field" and "Save field for reuse" move into a `MoreVertical` kebab menu using a newly-scaffolded `dropdown-menu` component (`frontend/src/lib/components/ui/dropdown-menu/`, via `npx shadcn-svelte add dropdown-menu` - built on `bits-ui`, already a dependency, so no new package). A kebab was chosen over a settings-cog icon (the owner's other suggestion) because a cog conventionally signals "configuration," not "actions on this item"; bits-ui's menu handles touch/keyboard/positioning itself, meeting the mobile requirement without extra work. This is the first use of a dropdown menu anywhere in the app - a real precedent now exists for the next row-action question.

**Decision (74):** `attributes-editor.svelte`'s `fieldEntry` snippet now wraps the widget/input in a `ring-destructive/60` ring (150ms transition, §22's "state change" bucket) whenever the field has an error, and sets `aria-invalid` on the plain-text `Input` fallback. Deliberately no shake or other one-off animation - matches §16a's soft, non-alarming tone already established for required-field feedback. `aria-invalid` is not threaded into the per-kind `Widget` components (rating, choice, date, ...), since each has its own prop contract; left for later if wanted.

**Decision (75):** Per-item overlay fields (WI-19d's `extra_schema`) get a small "Per-item" badge next to the label in `attributes-editor.svelte`, reusing the opaque-field "custom" badge styling from `field-kind-row.svelte` for visual consistency. Node-type fields get no badge (the implicit, default case). Per-item custom details no longer exist to distinguish (retired by the WI-18 revision), so this only separates the two kinds that remain.

**Rationale:** All three were reviewed together since they're all about the same underlying pressure (the field row accumulating more distinct pieces of information and actions as the spec has grown); 74 and 75 got small, additive visual treatments reusing existing styles, while 73 stayed as-is rather than trading a real crowding problem for a bigger, unproven interaction pattern.

---

## Weak ETags to survive a compressing proxy (open question 76)

**Decision:** `shared_kernel/etag.py`'s `etag_from_entity` now emits weak ETags (`W/"<digest>"`), not strong ones. `ConditionalRequest.check_get`/`check_patch` (`entrypoints/api/shared/http/conditional_request.py`) compare `If-None-Match`/`If-Match` against the current ETag with a leading `W/` stripped from both sides first, so a weak and a strong form of the same underlying tag are treated as equal.

**Root cause (found from live Network-tab evidence, not guessed):** `frontend/nginx.conf` gzip-compresses `/api/` JSON responses. Something in the proxy chain in front of the backend rewrites a _strong_ ETag to a _weak_ one whenever the response it's attached to actually gets compressed (confirmed directly: a 412 response, which has no body and so is never gzipped, kept the backend's original strong ETag untouched; the very next 200, which did have `content-encoding: gzip`, carried a weak one). The frontend's ETag cache correctly stores whatever the response actually said - the weakened value - so the following PATCH's `If-Match` carried that weakened form, while the backend recomputed a fresh strong ETag and did a strict string comparison against it. Mismatch, every time a save followed a compressed GET, which is normal browser behaviour - hence "the first save always fails, the second always succeeds" (the 412 response clears the client's cache, so the retry sends no `If-Match` at all and the conditional check is skipped).

**Rationale:** Weak validators are specified to survive exactly this kind of representation change (RFC 7232 §2.1) - emitting one ourselves from the start makes a downstream rewrite a no-op instead of a footgun. The comparison-side tolerance is defence in depth in case some other layer someday does the reverse (adds a `W/` that wasn't there) or a client normalises it away.

**Since (2026-12-14):** `starlette-compress` 3.0.4 marks a strong ETag weak when it compresses, so every `If-None-Match` comparison goes through `etag_matches`, the manifest's included.

**Not investigated:** which specific layer (nginx itself, or something between it and the public domain) performs the rewrite - the fix doesn't depend on knowing, and chasing it further across infrastructure outside this repo wasn't worth it once the fix was clear.

---

## Media gallery re-skinned on shadcn-svelte's Attachment component; NativeSelect over the custom Select

**Decision:** `media-gallery.svelte`'s hand-rolled square-tile grid (black-overlay hover actions on plain `<img>`/`<div>` tiles) is replaced with shadcn-svelte's `Attachment` component (`ui/attachment/`, scaffolded via `npx shadcn-svelte add attachment`), following the structure of its own docs examples (`attachment-image.svelte`, `attachment-states.svelte`) rather than inventing a bespoke usage: images render as `orientation="vertical"` media cards in the existing `grid-cols-3 sm:grid-cols-4` grid; everything else (PDFs, docs, ...) renders as smaller `size="sm"` `orientation="horizontal"` rows in a list below, per the owner's explicit split. Upload progress now uses `Attachment`'s real `state` prop (`uploading`/`error`/`done`) instead of a hand-rolled spinner div, with a scaffolded `Spinner` component (`ui/spinner/`, also from the docs' own `attachment-states`/`attachment-demo` examples) for the in-flight icon. All existing behaviour is preserved exactly: rename (inline, Enter/Escape), cover set/unset (images only), download, and the two-step delete confirm - now as an icon swap within `Attachment.Actions` rather than a floating black-overlay column.

Separately, `field-kind-row.svelte`/`GroupExtras.svelte`'s three dropdowns (field kind, display option, group sub-field kind) ended up on `NativeSelect` (`ui/native-select/`), not the custom `Select` scaffolded earlier the same session - `NativeSelect` is a themed wrapper around a real `<select>`/`<option>`, giving the requested "prettier" shadcn styling while keeping the OS-native picker on mobile (the concern that prompted reconsidering `Select`). The unused `ui/select/` scaffold was removed since nothing references it once the swap landed.

**Also resolved this session:** the owner asked about a `marker` component seen in the shadcn-svelte registry; it's an inline status/event-log line (icon + short text, built for chat/agent-timeline UIs - see `marker-demo.svelte` upstream), not a map marker, and doesn't fit anything in Menagerist's UI. Left uninstalled.

**Rationale:** Matching the docs' own example structure (namespace import `import * as Attachment from ...`, `Attachment.Root`/`.Media`/`.Content`/`.Title`/`.Description`/`.Actions`/`.Action`/`.Trigger`) rather than a custom composition keeps the component upgradable and consistent with how `Card`/`Dialog`/`DropdownMenu` are already imported elsewhere in this codebase. `NativeSelect` over `Select` for the three schema-editor dropdowns was a direct, explicit trade-off call by the owner after being shown both options' mobile implications.

---

## Single-image deployment: one `menagerist` container, not `menagerist-backend` + `menagerist-frontend` behind nginx

**Decision:** There is one published image, `menagerist`. The FastAPI process serves the built SvelteKit SPA itself (`entrypoints/api/spa.py`, a `StaticFiles` subclass mounted at `/` after every API router) instead of a separate nginx container proxying to the backend. `frontend_dist_path` (`MENAGERIST_API_FRONTEND_DIST_PATH`) controls it: set, the process serves the SPA alongside the API; unset (the default for local `poe serve-backend` dev), it's API-only. The root `Dockerfile` builds both in one multi-stage build - a Python stage that also dumps the OpenAPI schema (`menagerist schema dump`), a Node stage that generates the typed client from that schema and builds the SPA, and a distroless runtime stage with both outputs. `docker-bake.hcl` has one `menagerist` target (plus `local`, its single-platform `type=docker` variant for `poe docker-build`); `compose.yaml` runs Postgres plus one `menagerist` service (`serve --host 0.0.0.0 --migrate`, exposed on `8080:8000`).

**Rationale:** Nothing had been published yet, so there was no compatibility cost to dropping the split. A reverse proxy in front of a single backend process earns its keep when it terminates TLS, load-balances across replicas, or fronts more than one origin - Menagerist is single-process and self-hosted behind whatever the operator already puts in front of it (their own reverse proxy, a tunnel, or nothing). Running nginx purely to serve a handful of static files and forward `/api/*` added a second container, a second set of security headers to keep in sync with the backend's `SecurityHeadersMiddleware`, a duplicate 10 MB upload cap that silently disagreed with the backend's real 100 MB limit, and a second image to build, scan, and version. `SpaStaticFiles` reproduces nginx's behaviour exactly (hashed `_app/immutable/*` cached a year, other files an hour, missing asset-like paths 404 instead of falling back to the shell, dotfiles hidden except `.well-known`, `/favicon.ico` → `/favicon.svg`, the SPA shell never cached) and mirrors `frontend/nginx.conf` line for line - no serving behaviour changed, only where it runs (the same OS process as the API, not a separate container). `serve --migrate` folds the standalone `migrate` compose service into the app's own startup for single-instance deployments; multi-instance deployments still run `migrate upgrade` as a separate step.

**Tradeoff:** The image is CPU/framework-coupled to Python for something that's pure static file serving - nginx would out-perform it under heavy static-asset load. Not a concern at Menagerist's scale (self-hosted, single operator, no CDN-scale traffic). If that changes, the split can come back; `frontend_dist_path` being a plain setting (not baked into the app's structure) keeps that reversible.

---

## Quantity and choice as table sub-fields; usage/purge extended to group sub-keys

**Decision:** `quantity` and `choice` are now `canBeSubField: true` (a table column can be a quantity or a choice, not just text/number/boolean/date/rating). Backend `count_with_attribute`/`list_with_attribute` (both `NodeRepository` and `EdgeRepository`, SQLAlchemy and in-memory adapters) and the `Count/PurgeNodeTypeAttributeUsage`/`Count/PurgeEdgeTypeAttributeUsage` use cases and their routes take an optional `sub_key`: with it, `key` names a group array and matching/purging happens per row (via `jsonb_array_elements`, not a hand-built JSON path string) instead of against the top-level value. Frontend: removing a choice columns option is advisory (remove immediately, warn after if in use - WI-10 style); removing a column itself queries usage first and requires confirming if any items hold it (WI-9 style) - but a removed column has no archive/restore step, since none existed for columns before this either; confirming is the permanent action, there is no separate purge call.

**Rationale:** The owner asked for parity with the existing top-level field in-use checks when making more types nestable, rather than adding new types silently and leaving column removal unchecked. Building full archive/Undo/"Removed columns" infrastructure for table columns (mirroring WI-8 exactly) was explicitly scoped out as bigger than needed; a confirm-before-delete gate keeps the safety property (no silent data loss) without a second archive-restore surface.

---

## Ordered list (`list`) and checklist (`checklist`) field types

**Decision:** Two new field kinds. `list` stores a plain array of free-text strings with a purely cosmetic `display: numbered|bulleted` "Show as" option (storage unaffected either way). `checklist` stores an array of `{text, done}` objects, with a real, persisted boolean tick per item. Checklist is not a `list` display variant: `list`'s display option is designed to never change storage, and a tick is real data, not a rendering choice, so it needed its own kind and its own stored shape. Both are `canBeSubField: false`, not highlightable, matched only by an explicit `x-menagerist.kind` (never inferred from shape alone), and need no `x-menagerist.columns`-style ordering bookkeeping (JSONB array order survives a save/reload for free; only object-key order needs it).

**Rationale:** The owner asked directly for an ordered-list kind (already a documented but unscheduled candidate in `further-field-types.md`), then separately asked for a checklist while discussing list display styles. A first instinct to fold checklist in as a third `display` value on `list` was rejected: that option only ever controls presentation in this codebase (boolean's switch/checkbox/buttons behave identically), and overloading it with a storage-shape change would break that invariant for every future reader of the code. `attributesToRows` must check the schema's declared `checklist` kind before its existing generic array-of-objects fallback (shared with `group`'s untyped-key catch-all) - otherwise a checklist's boolean `done` silently degrades through the group cell coercion path built for arbitrary string-typed table columns, always producing `false`. A regression test locks this ordering in (`attributes-editor.test.ts`).

The implementation notes for this work item are in the `archive/initial-implementation` tag (`docs/field-types-spec/`).

---

## Bugfix: a quantity's read-mode display showed only the unit

**Bug (user-reported):** A quantity field's read-mode rendering (the item detail page, and a quantity table column) showed only the unit (e.g. "g"), dropping the numeric value entirely.

**Root cause:** `quantityText` (`field-types/quantity/format.ts`) only accepted a JS `number` for `value`. Every read-mode caller reaches it through `attributesToRows`, which stringifies every sub-value of an object-typed field for editing (so a stored `180` arrives as the string `"180"`) - `typeof value === 'number'` was therefore always false for that path, silently dropping the numeric part while the unit (a string already) passed through untouched.

**Fix:** `quantityText` now also accepts a numeric string, converting it with `Number(...)` and validating with `isNaN`. Covered by new cases in `quantity.test.ts`.

---

## Hybrid Tooltip/Popover for touch devices; `date-fns` for relative time

**Decision (tooltip):** New `ui/popover-tooltip/` component (`Root`/`Trigger`/`Content`, same shape as `ui/tooltip` and `ui/popover`): at runtime, `MediaQuery('any-hover: none')` (from `svelte/reactivity`) picks `Popover` (tap-to-open) on a touch device or `Tooltip` (hover-to-open) otherwise, so call sites don't change. Both real usages (`node-summary.svelte`'s card-highlight tooltips, the item detail page's "Added/Updated X ago" timestamps) now import this instead of the plain `Tooltip`.

**Root cause:** confirmed directly in the installed `bits-ui` (2.19.0) source, not just from the upstream shadcn-svelte issue's age: `Tooltip`'s `pointerenter`/`pointermove` handlers explicitly bail on `e.pointerType === 'touch'`, and `pointerdown`/`click` only ever close it, never open it. Combined with this app's `tabindex="-1"` on both trigger spans, these two tooltips were completely unreachable on a touch device, not merely awkward.

**Rationale:** matches the community-vetted fix from the linked upstream issue (huntabyte/shadcn-svelte#1044) - a maintainer-suggested "conditional check of which device a user is on and swapping between `Tooltip` & `Popover`" - adapted to this repo's own themed wrapper components (self-closing pass-throughs, like every other `ui/` primitive here) rather than the community snippet's slightly more verbose re-render pattern, which is unnecessary once `child`/`children` already flow through via prop spreading the way every other wrapper in this codebase already relies on.

**Decision (relative time):** `formatRelativeTime` (`lib/format-date.ts`) now uses `date-fns`'s `formatDistance(date, now, { addSuffix: true })` instead of a hand-rolled `Intl.RelativeTimeFormat` walk over fixed unit thresholds. Its "Just now" special-case for sub-45-second differences was removed on request; the function now returns exactly what `date-fns` produces at every threshold (e.g. "less than a minute ago"), no override layer on top.

**Rationale:** requested directly, for `date-fns`'s more conversational wording ("about 2 hours ago", "over 1 year ago") than a bare numeric `Intl.RelativeTimeFormat` count. English-only was an explicit, deliberate trade-off (confirmed with the owner): the previous implementation auto-localised via `Intl.RelativeTimeFormat(undefined, ...)`, which `date-fns` does not do out of the box (would need per-locale imports wired to the browser's detected language) - not worth it for a self-hosted personal app.

---

## Kind-change matrix entry for `quantity`; field groups (WI-19b, scoped)

**Decision (kind-change matrix):** `kind-changes.ts`'s `ALLOWED` map now lists `quantity: ['quantity']` explicitly, matching `group`'s existing self-only entry. Behaviour is unchanged (`allowedKinds` already fell back to `[original]` for any kind missing from the map), but every other kind is listed explicitly there and `quantity`'s omission read as an oversight rather than a deliberate choice. `choice` already had an entry (`['choice', ...TO_TEXT]`) from WI-15/WI-10; only `quantity` was missing.

**Rationale:** `quantity`'s stored value is an object (`{value, unit}`), not a scalar, the same reason `group` is self-only - switching it to `text` would leave a stored object under a `type: 'string'` schema until the value itself was re-entered, unlike a genuine number-to-text widening.

**Decision (WI-19b, field groups):** Implemented the "field groups" half of WI-19b - saving a schema editor section as a `field_set` preset ("Save field group for reuse"), inserting one into a node type's schema as a new labelled section ("Add saved field group…" in `schema-editor.svelte`), the `settings/saved-fields` "Field groups" listing (was a placeholder), and applying a field group ad hoc to a single item's `extra_schema` overlay ("Add saved field group…" in `attributes-editor.svelte`, alongside "Add field"). `$lib/presets.ts` gained `fieldSetToDefinition`/`definitionToFieldSet`; `SavePresetDialog`'s `kind` prop widened to include `field_set`. No backend change was needed - the `presets` module (WI-19a) already stores and validates all three preset kinds generically.

**Scoped out of this session, left for later (see `wi-19-presets.md`'s WI-19b bullets):**

- **"Add these to `<item type>` instead"** when applying a field group ad hoc - not built as a bulk action. The existing per-field "Make this a field" action (promotes one overlay field to the node type at a time, already shipped) covers the same end state one field at a time; a type author can also use the schema editor's own "Add saved field group…" directly. A dedicated bulk-promote endpoint was judged more than this session's scope justified without a way to exercise it end to end in this sandbox (see the environment note below).
- **"Copy details from another item"** (copy another item's overlay field _names_, not values, into the current item) - needs a new item-picker UI (search across nodes, ideally of the same type) that doesn't exist yet in a reusable form; the closest precedent (the item page's multi-select connection picker) loads all nodes client-side and is specific to that flow. Not started.

**Environment note:** frontend client codegen (`poe generate-frontend-client`) could not be run in this sandbox - the backend CLI fails at import time under the container's Python 3.14.0rc2 with a pydantic/typing incompatibility inside `pydantic`'s own 3.14 forward-compat shim (unrelated to this repo's code; `app.shared_kernel.cqrs.UseCase`'s `TYPE_CHECKING`-only `Actor` import confirms the codebase is intentionally written for 3.14's lazy annotation evaluation, so downgrading the interpreter isn't a fix either). Verified instead with a local, un-committed stub of `src/lib/api/generated/` (that directory is gitignored) sufficient to run `eslint`, `prettier` and the full `vitest` suite (300/300 pre-existing tests still pass; the two ETag-interceptor test files were excluded, since they assert on the stub's necessarily-fake HTTP behaviour, not on anything this session changed). `svelte-check` was not clean, but every error traced to the stub's loose typing (`any`/`never` on response shapes it can't know), not to real code - none were inside a file this session touched. Regenerate the real client and re-run `poe check` before trusting this fully.

## Keyboard shortcuts: one registry, one listener, guarded by target

**Decision:** Shortcuts go through a single registry (`frontend/src/lib/shortcuts.svelte.ts`) that components register into and out of via `$effect`. The root layout attaches **one** long-lived `keydown` listener (`attachShortcuts`) built on [tinykeys](https://github.com/jamiebuilds/tinykeys) v4, which reads the registry at key-press time. The help overlay (`?`) renders whatever is registered. Shipped set: `g c` / `g s` / `g e` (navigate), `n` and `Cmd/Ctrl+K` (quick capture), `/` (search, from any page), `?` (help), and on an item `e` / `Esc` / `Cmd/Ctrl+S`; plus arrow-key movement between text cells in table (group) fields.

**Rationale (why not the design in the plan):** the plan's registry kept the list in `$state` and rebuilt the tinykeys binding map in a root `$effect`. Browser e2e runs showed that was unsound, in three ways the unit tests could not see:

- `$state` deep-proxies stored objects, so `filter((d) => d !== def)` compared a proxy with the raw object and never unregistered anything; and reading `active` inside each caller's `$effect` made every registering effect depend on the registry, so effects re-ran each other in an endless loop that froze the app.
- Using `$state.raw` and `untrack` fixed the loop, but a read-modify-write of state inside effect _cleanups_ still returned a stale value within a flush, so a cleanup overwrote a registration made moments earlier (after `Esc` cancelled an edit, `e` stopped working).
- Rebinding tinykeys on every registry change also reset its pending-sequence state, so a half-typed `g` could be lost.

So a plain private array is the source of truth, `active` is a write-only `$state.raw` snapshot for the help dialog, and the single listener needs no reactive dependencies. Rule of thumb: do not read-modify-write Svelte state from effect cleanups.

**Guards** (all in the registry, so every shortcut gets them): skip when the target is an input, textarea, select or contenteditable; skip when the target is inside a dialog, alertdialog, listbox or menu; skip when `event.defaultPrevented` (bits-ui's escape layer prevents default on `document` before our `window` listener runs, so without this `Esc` closing an overlay also cancelled the edit underneath); `allowInInputs` opts a shortcut out of the first two. tinykeys' own default `ignore` drops every form-element event, which would have made `allowInInputs` dead, so a custom `ignore` keeps only repeat and IME-composition filtering.

**Layout-dependent keys:** tinykeys rejects an event with a held modifier the binding does not declare, so `?` and `/` are registered as `[Shift]+?` and `[Shift]+/` (optional Shift). `formatKeys` hides the optional part in the overlay.

**Cross-page search:** `/` off the items list navigates to `/items?search=1`, which the list page turns into a focus. That page now clears the parameter with `goto(..., { replaceState: true })`; the previous raw `history.replaceState` discarded SvelteKit's history state and broke the Back button.

**Update 2026-10-08:** `/` now opens the global search popup (`lib/components/search-palette.svelte`, opened through `searchPaletteController`) from every page, including the items list, so `?search=1` is gone. The popup's "See all results in Items" row goes to `/items?q=...`; the items page applies `q` (trimmed, capped at 200 characters) to its search box and then removes it from the URL, so the same link works again later. Separately, tinykeys stops at the first completed binding and leaves the other bindings half-matched, so a stale `g e` swallowed the next `g` once nothing rebuilt the handler between navigations (earlier, page-level registrations masked this). `attachShortcuts` now rebuilds the handler after any binding fires; `tests/shortcuts.test.ts` and an e2e test cover back-to-back sequences.

**e2e tooling changes made along the way:** the Playwright suite now starts its own servers on ports 8100/5273 (`E2E_BACKEND_PORT` / `E2E_FRONTEND_PORT`; the Vite proxy target is `MENAGERIST_API_PROXY_TARGET`) instead of 8000/5173. With the old ports Playwright reused, or collided with, any dev or deployed stack already on 8000 - the latter would have written test data into a real database. The default test timeout is 60s because cold Vite starts made the first multi-step spec time out. `poe sync` now downloads Chromium (`install-e2e-browser`); Linux system libraries are a one-off `sudo` step that `poe install-e2e-deps` prints rather than runs (`sudo` cannot prompt from inside `poe`, and resets `PATH` to root's older Node).

**Known gaps, deferred:** number-type table cells report no caret position, so `ArrowLeft` always leaves them and `ArrowRight` never does; an arrow key is swallowed when the destination cell has no `<input>` (choice, date, rating); the save e2e test hard-codes `Control+s`, so it fails on macOS (`ControlOrMeta+s` would fix it); the Vitest config cannot run `$effect`, so the registry's effect behaviour is covered only by the e2e suite.

## Mobile navigation: Search replaces Explore

**Update 2026-10-08:** Explore is only a "Coming soon" placeholder, so Search replaced it as the fifth entry of the mobile bottom bar (a button that opens the search popup, shown active while it is open) and Explore left the desktop top navigation too. The `/explore` route and the `g e` shortcut stay; Explore returns to the navigation when the connections map exists. The desktop header keeps its search icon button.

## Versioning preset definitions per kind, not the pack envelope

**Decision:** Each preset definition carries its own schema number (for example `"schema": 2` inside `definition`). Import and reads run an upgrade chain (v1 to v2, and so on) before validation. A data migration rewrites stored rows when a kind's shape changes. The pack envelope `version` (`PACK_VERSION`) changes only when the envelope itself changes, so a new list shape doesn't bump it.

**Rationale:** A pack holds presets of several kinds, and each kind's shape can change on its own. Bumping the envelope for a single kind would reject every pack that still uses the other kinds, and the import checks the whole pack first. Per-definition numbers also let old exports keep importing after a change.

**Not built yet:** no kind has changed shape, so the upgrade chain and the fixture of an old pack are deferred until the first change. When it lands, add the fixture to the pack tests, and keep the upgrade functions next to `preset_definitions.py`.

## One shared data file for ISO countries and currencies, generated by a script

**Decision:** `shared/data/iso-data.json` is the only copy of the ISO 3166-1 countries and ISO 4217 currencies. `scripts/generate_iso_data.py` (PEP 723 inline metadata, `pycountry` pinned) regenerates it through `poe generate-iso-data`. The backend reads it at migration time, and the frontend imports it through the `$shared` alias. The Dockerfile copies `shared/` into both builds.

**Rationale:** the Docker backend build copies only `backend/`, so data kept under `backend/` could not be read by the frontend (and the reverse), and a copy inside each tree would drift. `pycountry` as a runtime dependency added about 21 MB to the image for roughly 60 KB of data, so it runs only as a generator. X-prefixed currency codes are excluded, because ISO 4217 reserves them for metals, funds and "no currency". The app-local currencies GPL and ZRU are added to the generated file with `add_entry`, so the frontend has one list.

**Consequence:** currency names follow ISO (for example "Pound Sterling"). A seeded list does not update on databases that already ran its migration.

## Live-linked choice lists (backend first)

**Decision:** a choice field can reference a saved choice list by id (`x-menagerist.list`) rather than copying its options. Writes strip `enum` from referencing fields and refuse unknown references. Reads and validation resolve the options from the list. A referenced list cannot be deleted while in use; that guard is not built yet.

**Rationale:** copying a large list such as Countries into every field that uses it stores hundreds of strings per field, and a later edit to the list never reaches those copies. Resolution happens in the use case, outside the unit of work, through a graph-owned port, so `graph` never imports `presets` and the architecture rules still hold. A missing list at read time leaves the field unconstrained rather than blocking every save. Writes are strict, so the case should not arise.

**Not decided:** how an exported node-type pack carries referenced lists (inline the options, or ship the list with the pack).

## Built-in presets are hidden on request, not removed

**Decision:** built-in presets stay in the database and in every picker. A "Show built-in" toggle hides them on the settings page and in the picker. The choice is stored per browser in `localStorage`.

**Rationale:** the built-ins are the only example content a new user has, so they must stay available, but they crowd the screen once a user has their own. A server-side setting would be per instance, and this is a per-viewer preference.

## Example packs: an `examples` module, not the presets format or a `source_pack` column

**Decision:** optional example packs (item types, connection types, items, connections and presets) live in their own `examples` module. A pack is a JSON file shipped inside the module (`modules/examples/packs/`, listed by `index.json`). Installing records every entity it creates in an `example_installations` row, so removal knows exactly what the pack owns.

**Rationale:** the presets pack format describes reusable field definitions, not items and connections between them. A `source_pack` column on nodes and types would touch every table, and every query that lists them, to answer a question only one screen asks. The module owns its own ports (`PresetTarget`, `GraphTarget`) and never imports `graph` or `presets`; the adapters that call the real use cases sit in `entrypoints/api/shared/bridges/example_targets.py`, beside `preset_usage.py`.

**Consequence:** the packs are package data, not content in `shared/`, which is only for files both the backend and the frontend read.

## Example install is per-module commits with compensation, not one transaction

**Decision:** installing is an ordered list of steps (presets, connection types, item types, items, connections). Each step goes through the real use case of the module that owns the entity, commits on its own, and is recorded in the installation straight away. If a step fails, the installation is marked failed and everything already created is removed again.

**Rationale:** `graph` and `presets` each own their unit of work, and bounded contexts accept eventual consistency rather than a cross-module transaction (see ARCHITECTURE.md). Recording each entity as it is created means a crash part-way leaves a record of exactly what to clean up. Modelling install as a list of steps also lets media (example images) become another step later without reshaping the use case.

## Removing examples keeps anything the user has touched

**Decision:** an installed entity records a content hash. Removal runs in reverse order and, per entity, applies the first matching rule: already gone, edited since install (hash differs), carries the user's own data (connections or files), still in use by something the pack did not create, otherwise remove. Anything kept is reported with its reason. A preset that existed before the install is never owned by it.

**Rationale:** people explore by editing and connecting examples. Silently deleting something they changed would destroy their work, and keeping everything would defeat "remove them when you're ready". A hash compares what is stored with what the pack wrote without needing an `edited` flag on every entity.

**Consequence:** anything kept also keeps the item types it uses. This applies equally to an edited item or an edited collection (which keeps all its example items). Reinstalling used to be refused because of this; see the update below.

**Update (2026-10-09):** reinstalling re-adopts what the pack kept, instead of refusing (409) or duplicating. The installer walks the pack's installations newest first; for each kind and ref the newest record decides, and it is adoptable only if that record was kept (a later removed or owned record supersedes older ones). It is adopted only if the entity still exists and, for item and relationship types, still has the slug the pack specifies. Otherwise it is created fresh, and a slug taken by something that is not a kept example is still a 409. An adopted entity is recorded as owned by the new installation with the original content hash from the kept record, not its current content: adoption never reduces protection, so an edited item still reads as edited and is kept again on the next removal. The install result reports `adopted` beside `created`, and a failed install rolls back by the same hash rule, so adopted edits survive it. Known limit: an adopted collection is left as the user has it, so items created afresh on this install are not added to it.

**Update (2026-10-08):** an item on a live collection is kept for the same "user data" reason, so the reason now reads "has your connections, files or collections". Installs recorded before this keep the old wording, which the frontend still maps.

## The application owns every constraint; database indexes are backstops

**Decision:** type slugs are unique among live types through a partial unique index (`WHERE deleted_at IS NULL`), and the use cases check the same rule before writing. A soft-deleted type's slug can be reused.

**Rationale:** with soft delete everywhere, a plain unique index made removing and re-adding examples fail on the deleted row's slug. The domain and application layers must reject bad input with a useful message; the database index only catches what slips past, and must agree with the application's rule.

## First-run link to examples, no wizard

**Decision:** an empty Home shows one primary button (add your first item) and a small text link, "Or look around with some examples", to Settings > Examples. While examples are installed, Home shows a dismissible line saying so. There is no onboarding wizard.

**Rationale:** the product problem is that people cannot tell what Menagerist is for until they see connected items, so the way to examples must be visible at first run. A wizard would put a decision in front of someone who has not seen anything yet, and the link keeps a single primary action (DESIGN_GUIDELINES sections 3.5 and 3.6).

## A generic bundle layer for import and export is deliberately not built yet

**Decision:** example packs have their own format and installer. A shared bundle layer for importing and exporting items, collections and types (the same format for examples and for user data) is a planned later phase, not part of this work.

**Rationale:** there is one consumer today. The merge policy (what happens when an imported slug or item already exists) and how an export refers to its own entities would both be guesses. When import and export arrive, the pack format's local `ref`s and the installer's ordered steps are the intended starting point.

**Not decided:** whether add-on packs that need another pack (`requires`) become part of that bundle layer.

## Collections are named lists of items, in their own module

**Decision:** a collection is a first-class entity, not an item. It has a name, a slug, an optional description and an owner, and it refers to items by id: an item can be in any number of collections, and deleting a collection never deletes or changes items. It lives in its own `collections` module. Only manual collections are built; the `kind` field leaves room for dynamic ones (a saved search, #190), which wait until search can filter on more than type, text and favourite.

**Rationale:** modelling a collection as an item with "contains" connections would put one more concept into every list, search and type picker, and a person grouping their vinyl does not want a record. A folder that items live in was rejected: it would force each item into one place and tie type and fields to the folder. `graph` already holds four concepts, and the ownership and visibility rules apply to collections in ways they do not apply to items, so they belong in a module of their own.

**Consequence:** a collection's page reuses the item cards, the search box, the list and grid views and the Examples filter, but not the items page's type filter (yet). It deliberately does not share its list code with the items page. Collections are shown to people as "collection"; the words "shelf", node, edge and graph do not appear.

## Collection membership is by id, and liveness is checked when reading

**Decision:** a membership row stores a collection id, an item id and when it was added, with no foreign key to items. Deleting an item leaves its rows alone. Every read goes through an `ItemLookup` port that returns which of a set of ids are live items, so counts and lists ignore deleted ones.

**Rationale:** modules reference each other by id and accept eventual consistency, so `collections` cannot cascade into `graph`'s tables, and item deletion needs no cleanup step that could be forgotten. The cost is one extra lookup per collection when counting, which is chunked and cheap at the sizes expected.

## Two ports and one filter join collections and items

**Decision:** `collections` never imports `graph`, and `graph` never imports `collections` (architecture tests enforce both directions). `collections` owns `ItemLookup`; `graph` owns `CollectionMembers`, used by the `?collection=<id>` filter on the item list. Adapters for both live in `entrypoints/api/shared/bridges/`, which may import both modules. The filter passes the member ids to the item query as an `ids` restriction, so the search, type and favourite filters, paging and the total all work unchanged.

**Rationale:** the same pattern as `examples` and the choice-list source. A missing or deleted collection is a 404, so an empty collection (an empty list, total 0) is distinguishable from a wrong id.

**Consequence:** the ids go into an `IN (...)` list, which is fine for hundreds or a few thousand items (the database caps bind parameters at 32 767). If collections grow far beyond that, switch the adapter to a join; the port hides it.

## A collection's ETag covers its item count and its membership

**Decision:** the response includes `item_count`, so the ETag is built from the collection's `updated_at` and the live item count, and adding or removing items bumps `updated_at`. `If-Modified-Since` is ignored when `If-None-Match` is present, and `If-Unmodified-Since` when `If-Match` is present, as RFC 9110 requires.

**Rationale:** an ETag from `updated_at` alone gave a stale 304 when an item was deleted elsewhere. Browsers send both validators, and the old fall-through to the date check re-introduced the same bug, so it had to be fixed in the shared helper as well. Other routers' ETags are unchanged because the new input is optional.

**Consequence:** an `If-Match` taken before a membership change now fails with 412 on rename, which is correct because the collection changed.

## Collection slugs: immutable, derived from the name, unique among live collections

**Decision:** each collection has a slug for pretty links. It is derived from the name (`slugify`, falling back to `collection`, then `-2`, `-3` until free) or given explicitly, and it never changes on rename, so a saved link never breaks. It is unique among collections that have not been deleted (a partial unique index backs the check), so a deleted collection's slug can be reused. Slugs are global for now.

**Not decided:** per-owner uniqueness when multi-user arrives; that is an index and use-case change in one place. (Decided 2026-10-10: unique per owner; see the accounts entry.)

## Collection ownership is stored but not enforced: a precondition for multi-user

**Superseded (2026-10-10)** by [Accounts and private ownership (multi-user Stage 1)](#accounts-and-private-ownership-multi-user-stage-1): every collection path is now scoped to its owner. Kept for history.

**Decision:** every collection records an `owner_id` and a `visibility` (private), and use cases take the acting user, but nothing is checked yet because there is one fixed user. Enforcement through `AuthorizationPort` is a hard precondition for shipping multi-user, on every path that touches a collection: get, list, update, delete, adding and removing items, and the read path behind `GET /node?collection=`, where the `CollectionMembers` bridge and `ListNodes` will need to take the requesting user (a port-signature change, not a one-line check).

**Rationale:** the rest of the application is wired the same way (permissions are wired, not enforced). Adding owner checks now could wrongly reject legitimate callers, such as the system user, and would be tested against a user model that does not exist. An automated review flagged the missing owner checks as an authorisation gap; they are deliberately absent until multi-user, and this entry is where that is written down.

**Consequence:** if multi-user ships without this work, any user could read, change or delete another user's collections.

## Collection errors: 400 for domain validation, 422 for malformed requests

**Decision:** a blank name, an unknown item id and similar domain failures return 400, the application's existing mapping for domain `ValidationError`. Requests that fail Pydantic validation (a name over 120 characters, more than 500 ids in one request, a malformed id, unknown fields) return 422. The client treats both as "invalid input".

## Example packs can ship collections, installed last and removed first

**Decision:** a version 2 pack has an optional `collections` section: named lists of the pack's own items. `examples` owns a third target port, `CollectionTarget`, and `entrypoints/api/shared/bridges/example_targets.py` implements it over the real collections use cases, so `examples` still imports neither `graph` nor `collections`. Install creates collections as the last step, after connections. Removal runs collections before items. A collection's recorded content is its name, description and the sorted ids of its live members, so renaming it, changing the description or adding, removing or deleting any member makes it "edited", and an edited collection is kept.

**Rationale:** collections are the way to show that items can be grouped without being typed or connected differently, and a pack is the right place to demonstrate it. Removing them before their items means an unedited example collection stops counting as a reason to keep its members. An example item that is on any collection that survives (the user's own, or an edited example one) counts as user data and is kept, in the same way an item with your own connection is. The collections module derives the slug, so a pack collection can never clash with the user's own.

**Consequence:** anything kept also keeps the item types it uses, so reinstalling the pack re-adopts what was kept (see "Removing examples keeps anything the user has touched"). Example collections carry the same "Example" badge as example items and types, and `GET /example/entities` lists their ids.

## Add-on example packs require other packs and never change them

**Decision (2026-10-09):** a pack format 4 pack may list `requires` (a list, so a bridge add-on can need several packs) and refer to a required pack's types and items as `pack:ref`. An add-on only adds: it never changes a required pack's types or items, and everything it creates is recorded in its own installation. Removal is blocked, not cascaded: a pack cannot be removed while an add-on that requires it is installed (or half installed), and the message names every dependant. An edited add-on connection is kept when the add-on is removed, and then counts as the person's data on the base item, so a later removal of the base pack keeps that item.

An add-on item of a base item type inherits that type's cover style, read through the catalogue, so it gets a generated cover and is removed with the add-on. Add-ons that ship: `games-extras` (Extra board games, needs Board games) and, from 2026-11-15, `storage` (Board game storage, needs Board games; see the catalogue entry's #347 update). The Film soundtracks add-on was converted to links declared by Music (2026-10-14, see "Optional links between example packs").

**Note:** the blocking is derived from the current catalogue's `requires`, not recorded at install time. A later pack update that drops a `requires` would lift the block. Nothing the person made is lost by that, because touched base items are kept as user data.

## Grouped search fans out on the client; ranking is per group

**Decision (2026-10-09):** the search popup (`/`) shows Items, Collections, Item types and Pages. It fans out on the client behind `searchEverything` (`frontend/src/lib/palette-sources.ts`); a backend search endpoint is deferred. Item types (listed once and cached) and pages (a fixed list) are filtered locally. Collections gained an optional `q` on `GET /collection`. Ranking is per group (exact, then prefix, then word-prefix, then other); there is no ranking across groups, and group order is fixed. A source that fails shows a retry row for its group only, and "Nothing found" appears only when every source answered and all were empty.

**Accents:** matching is accent-insensitive on the server (`unaccent`) and in the local filters and match context (`foldText`), so "cafe" matches "Café" and the reverse.

**Connection text (#1354):** the search box says why an item was found by text on a connection. `ItemSource` reads the item's first 50 connections, and when no word of the item itself matches, the first connection holding the text gives `via_item` (the item at its other end) and `via_text` on the hit; the popup shows "Connection to Corner shop: Signed copy". `find_connection_matches` (graph application) does the reading for both: `ListNodes` returns it as `connection_matches` when `connections` and `q` are set, `NodeResponse.matched_connection` carries it, and the Items page and collection lists show it on the card. The search box reads it from the same list.

**Consequence:** one keystroke burst costs up to two requests (items, collections); a single endpoint would cut that and allow cross-group ranking.

**Collections follow-up (2026-10-09):** the collections page gained a search box that uses the collection `q` (same debounce, `?q=` pick-up and "Nothing matched" state as the items page). When the popup's Collections group is full (`GROUP_CAPS.collections` rows, so more may exist) it adds a last "See all collections" row that opens `/collections?q=...`. It is a normal row of that group: it joins arrow-key navigation, is disabled while the group is stale and follows the same focus rules.

## Text search ignores accents via the unaccent extension

**Decision (2026-10-09):** "cafe" finds "Café" and "café" finds "Cafe". Postgres matches with `unaccent(column) ILIKE unaccent(pattern)` (LIKE escaping unchanged) for item name, description and attribute values, for attribute-value suggestions, and for `q` on collections. A migration runs `CREATE EXTENSION IF NOT EXISTS unaccent`; its downgrade is a deliberate no-op because the extension may be shared. The in-memory repositories fold the same way (Unicode NFD, drop combining marks, casefold), each module with its own small helper so `graph` and `collections` stay independent. This replaces the earlier "accents are not folded" note in the grouped-search entry.

**Rationale:** `unaccent` is a trusted extension on Postgres 13+, so the application role can create it without superuser rights.

**Consequence:** no index is affected because none exist on these columns; if one is added later it needs an immutable wrapper around `unaccent`. Characters such as "ß" or "ø" follow the extension's rules in Postgres but not the in-memory NFD fold.

## Example packs generate covers as removable PNGs

**Decision (2026-10-09):** pack format version 3 lets an item type declare `cover: {style}`; installing draws a cover per item of that type (records get a sleeve, films a poster, board games a box, recipes a card). Covers are PNG, not SVG, because the media module treats SVG as unsafe and refuses it. Rendering is deterministic from the item name (colour and initial), so a reinstall gives identical bytes. `examples` owns a `CoverTarget` port, bridged to media in `entrypoints/api/shared/bridges/`, so it imports neither media nor graph.

**Removal:** a cover is a removable entity settled before items, so a pack's own cover is never counted as the person's file. An untouched cover is deleted; a cover the person replaced is their file, so it is kept and keeps its item. Reinstall re-adopts a kept cover and never takes over a cover the person added to an item that had none.

**Also fixed:** media's `Content-Disposition` now uses RFC 6266 encoding, so non-ASCII file names download correctly.

**Known limit:** the built-in Pillow font draws only ASCII initials; a name starting with another character shows "?". Every shipped item name starts with an ASCII letter. A bundled font would lift this.

## A second cover is a 409, not a server error

**Decision (2026-10-09):** attaching with `attribute_key=cover` to an item that already has a cover (`POST /media/{id}/attachments`, `POST /media/attachments`) returns 409 `CoverAlreadySetError` ("This item already has a cover. Set another image as the cover instead, or clear the cover first."). Before, the unique index `uq_media_attachment_cover` rejected the insert and the request failed with a 500. `AttachMedia` and `UploadAndAttachMedia` check first (the upload check runs before anything is staged); the SQL repository's `add()` also translates an `IntegrityError` on that one index into the same error inside a savepoint, so two racing requests get the 409 too. Other integrity errors are not translated. The in-memory repository enforces the same rule.

**Unchanged:** setting a cover with `attachments/cover` still replaces the previous one, and the example-pack cover bridge attaches without a key and then calls that endpoint, so it never hit this.

**Closed (2026-10-09):** two simultaneous set-cover calls on one item no longer reach the index. `SetMediaCover` first takes a transaction-scoped Postgres advisory lock keyed on the target (`MediaAttachmentRepository.lock_target`, `pg_advisory_xact_lock`), so the second call waits for the first to commit, then reads the new state and moves the cover; last write wins and neither call fails. An advisory lock was chosen over `SELECT ... FOR UPDATE` because the target may have no attachment rows to lock yet and the target lives in another module. The in-memory repository's `lock_target` is a no-op because its calls cannot interleave inside a use case. A set-cover racing an attach with `attribute_key=cover` is still settled by the unique index, giving the attach the 409.

## Built-in Countries stays a database row for now (2026-10-10)

**Decision:** "Countries" stays a built-in preset row (`builtin = true`, stable id from `uuid5("builtin:Countries")`), seeded by a migration from `shared/data/iso-data.json`, like "Condition grades" and the built-in fields and field groups. It does not become a separate shared-data source (`builtin:countries`) and there is no Country field type yet.

**Rationale:** every built-in preset is a row, so a virtual source would make Countries the odd one out and add code to the list, copy and in-use guards for one list. Fields reference the list by id and store country names, so nothing is copied around and nothing is broken. Currencies are different: they are not presets, only a list for the money field. Nothing needs more today: no pack or feature is waiting on it.

**Known gap, not fixed:** a seeded list is not refreshed on servers that already ran the migration, so a regenerated ISO file does not reach them. ISO country lists change rarely.

**If it ever matters:** sync the built-in rows from code and the shared file on startup, keyed by their stable ids (idempotent, leaving copies a person made alone), and let example packs reference a built-in preset by its stable id. A real Country field storing ISO 3166-1 alpha-2 codes, which can link, sort and later show flags, is a separate and larger change because existing fields hold names.

## Accounts and private ownership (multi-user Stage 1)

**Decision (2026-10-10):** Menagerist has local accounts, and everything a person creates (items, connections, collections, files, example installations) is visible to that person alone. This replaces "AllowAll authorization adapter in v1" and "Collection ownership is stored but not enforced". Sharing between people is Stage 2. The choices that matter long term:

**Passwords and sign-in**

- **Hashing is stdlib `hashlib.scrypt`, behind a hasher registry, not argon2.** No new dependency or image weight, and scrypt is an OWASP-recommended KDF. Every stored hash carries its scheme prefix (`scrypt$...`) and its parameters (N=2^15, r=8, p=1). `MENAGERIST_IDENTITY_PASSWORD_HASHER` names the scheme for new hashes, any known scheme still verifies, and an older hash is rewritten on the next successful sign-in. Parsing rejects out-of-bounds parameters so a tampered hash cannot force large memory use. Moving to argon2 later is one adapter.
- **The admin creates accounts with an initial password**, not invitation links. No email infrastructure exists, and links add expiry and token handling for no Stage 1 benefit. The user must change the password at first sign-in: `password_expired` is set on the account, and until it is cleared every content route answers 403 with problem type `password_expired` (the account routes still work). An admin password reset sets it again.
- **Sign-in goes through an `Authenticator` port.** Stage 1 has one adapter (local username and password) that returns a verified identity. OIDC and trusted-proxy-header sign-in (for people running Authentik or Authelia in front) become later adapters that reuse sessions, roles and the access policy unchanged.
- **Throttling is stored on the user row.** _(Superseded 2026-10-11 by "Sign-in throttle, disabled accounts and user-management permissions" below.)_ Five failed attempts within a fixed 15-minute window lock the account for the rest of the window (429 with `Retry-After`). The state needs no extra service, and the user row is read `FOR UPDATE` so concurrent guesses are serialised. Known cost: the 429 reveals that the username exists. Otherwise a wrong password, an unknown user and a disabled user give the same 401, and the unknown and disabled paths verify a decoy hash, so the expensive scrypt step takes the same time as for a wrong password. A small difference remains: a wrong password for a real user also writes the failure count and commits. The scrypt step runs with no database transaction open (the user is read, the password checked, then the row is locked and re-checked to record the outcome), so a flood of attempts cannot hold every pooled connection.
- **Sessions** are random tokens stored as hashes and sent in an HttpOnly cookie (`menagerist-session`). CSRF uses the double-submit pattern: a readable `menagerist-csrf` cookie that the client copies into an `X-CSRF-Token` header on every unsafe `/api/v1` call (sign-in, setup and status are exempt). CORS allows no credentials. Logout answers with `Clear-Site-Data: "cache"` so a shared browser keeps nothing of the previous person (browsers ignore it on non-secure origins other than localhost; the frontend also clears its own cache on sign-in and sign-out).
- **Before setup (no users)** every `/api/v1` route except the auth routes answers 401 with problem type `setup_required`, and the frontend redirects to `/setup`. After setup a missing session answers 401 `unauthenticated`. Health, version, docs and the SPA shell stay public.

**Access model**

- **Authorisation lives in an access rule, not in repositories.** _(2026-10-22: the `AccessPolicy` port is now the `AccessGuard`; see the entry at the end.)_ `AccessPolicy` was a `shared_kernel` port; the Stage 1 implementation is `OwnerAccessPolicy` (`entrypoints/api/shared/access_policy.py`). It is the only place that knows who may see or change what: `scope_for(actor)`, `assert_can_view/modify/delete(actor, owner_id)` (all raise `NotFoundError`, so existence never leaks) and `require_admin(actor)` (403). Administrators get no special view of other people's content.
- **Repositories take a required `AccessScope` criterion** (`AccessScope.of(user_id)` or `AccessScope.everyone()`) on every method that returns or counts content, so lists, searches, counts, keyset paging and ETags are filtered in SQL; filtering afterwards would break `Total-Count` and paging. Repositories contain no rules. A missing scope is a type error, and architecture tests plus a generated cross-user isolation test (every route, as a second user) enforce it. Stage 2 replaces `OwnerAccessPolicy` with a sharing policy and widens what a scope means in SQL; use cases do not change.
- **Connections and files have their own `owner_id`.** A connection is owned by its creator, and creating one needs both endpoints visible to that person. A media asset is owned by its uploader and attachments follow their asset; attaching needs an owned asset and a visible target (a media port, bridged to graph).
- **Owner columns stay nullable in the database in Stage 1** (items, connections, files, example installations; collections are NOT NULL already). A row with no owner is visible to nobody, and the domain requires an owner on construction. Making the columns NOT NULL is a follow-up migration once every deployment has claimed its data.
- **Collection slugs are unique per owner** (`(owner_id, slug)` among live collections), and `get_by_slug` is scoped.
- **Destructive structure operations are admin-only.** Deleting an item type or connection type (it clears the type on everyone's content) and purging an attribute run through `AuthorisedCommandHandler` with a permission. Usage counts and attribute-value suggestions are scoped to the viewer. Creating and editing structure stays open to every member.
- **Permission strings read `<module>:<resource>:<action>`** (for example `graph:node_type:delete`), declared as a `StrEnum` per module. `RoleAuthorizationAdapter` gives admins and the system actor every permission and members `MEMBER_PERMISSIONS` (empty today; _superseded 2026-10-22: it is now the 14 content permissions_). `GET /api/v1/me/permissions` returns the signed-in account's effective permissions as a typed list, and the frontend hides controls with `auth.can(...)`; the server still enforces them.
- **Example packs install per user.** `example_installations.owner_id` is added, the active-pack uniqueness becomes `(pack_id, owner_id)`, and pack targets run as the installing person, not the system actor. Shared types a pack needs that exist because another person installed the same pack are reused (never recorded as owned by this person, never removed by them); removal of a shared type keeps it while any person's content still uses it, using an all-scope in-use check. A clash with a type from anywhere else is still a 409.

**First run**

- **The first administrator claims existing data in the same transaction as setup.** `POST /auth/setup` (or `menagerist identity create-admin` when no accounts exist) creates the admin and gives them every row with no owner or a legacy owner (`UUID(int=0)` from example installs, `UUID(int=1)` from the old fixed API user). Soft-deleted rows are included. If the claim fails, nothing is created.
- **Setup is serialised by a Postgres advisory lock** (`lock_for_setup`), so two simultaneous first visits cannot create two administrators; the loser gets 409. Admin-removing changes (demote, disable) take a second advisory lock so two admins cannot remove each other. The last active administrator cannot be demoted or disabled.
- **Accounts are local only** in Stage 1. A forgotten administrator password is reset with `menagerist identity reset-password`.
- **The interactive API docs sign in through the API itself** (2026-10-11). `/api/docs` is our own Swagger UI page: `POST /auth/login` with "Try it out" stores the cookies, and a small same-origin script (`swagger-init.js`) adds `X-CSRF-Token` from the CSRF cookie to unsafe `/api/v1` calls. The header is deliberately not in the OpenAPI schema, which keeps the generated frontend client unchanged; the Authorize button is hidden because a Cookie header cannot be set from JavaScript.

**Testing time**

- **There is no `Clock` port.** Entities set timestamps with `datetime.now(UTC)` as before, and tests freeze time with `time-machine` (a dev dependency; it works on Python 3.14).

**Consequence:** until the follow-ups below land, `owner_id` is nullable on four tables and members hold no permissions beyond using the app.

---

## Sign-in throttle, disabled accounts and user-management permissions (2026-10-11)

**Decision (2026-10-11):** four changes to Stage 1 identity, made together.

**Sign-in throttle (replaces the per-user-row lockout).** Failed password checks are counted in a `sign_in_attempts` table behind a `SignInAttemptRepository` port (in-memory twin, SQL adapter). A counter is keyed on a SHA-256 hash of the lower-cased username, and separately on a hash of the client address, so it exists whether or not the account does: an unknown username locks after the same five failures with the same 429 and `Retry-After`, which removes the existence oracle the old design admitted. Limits are 5 per username and 20 per address in a fixed 15-minute window (`MENAGERIST_IDENTITY_SIGN_IN_USERNAME_ATTEMPTS`, `MENAGERIST_IDENTITY_SIGN_IN_IP_ATTEMPTS`, `MENAGERIST_IDENTITY_SIGN_IN_WINDOW_MINUTES`). The failure that reaches the limit locks until the window ends. A lock is evaluated before any password is checked; a locked attempt still verifies the decoy hash so it costs the same time. A failure is one `INSERT ... ON CONFLICT DO UPDATE`, so concurrent failures serialise on the row and none is lost. Success clears the username counter and leaves the address counter alone. Expired rows are deleted lazily on each recorded failure. `POST /auth/password` (change password) applies the same limits to its current-password check, keyed on the user id and the address. The old `users.failed_attempts`, `failure_window_started_at` and `locked_until` columns are dropped. _(Superseded 2026-10-12: the lock is no longer checked before verifying; attempts are reserved first, so a burst cannot overshoot.)_ Known cost: the address is `request.client.host` after Granian's proxy-header wrapper, which now trusts `X-Forwarded-For` only from peers in `MENAGERIST_API_TRUSTED_PROXIES` (addresses, CIDR networks or `*`, validated with pydantic's IP types; default `127.0.0.1`). Setting `*`, or listing a proxy that does not overwrite the header, lets the address counter be evaded or aimed at someone else's address. The username counter does not depend on it. An administrator lifts a username lock with `UnlockUser` (`POST /user/{id}/unlock`, `identity unlock`); a password reset also clears it.

**A disabled account is disclosed only after its password verified.** Correct credentials on a disabled account answer 403 `account_disabled` ("This account has been disabled. Ask an administrator."), so a person is not left guessing why a right password fails. A wrong password for a disabled account is the same generic 401 as any other, and every path spends one scrypt verify, so the answer is not a username oracle. A correct password on a disabled account is not a failure: it neither counts toward nor clears a lock.

**User management has its own permissions.** `IdentityPermission` (`identity:user:create`, `list`, `update`, `reset_password`, `unlock`) joins the catalogue; create, update, reset and unlock each imply list. The use cases run through `AuthorisedCommandHandler` / `AuthorisedQueryHandler`, so `PermissionAwareRoute` reflects them as `x-required-permission` and `/auth/me/permissions` lists them. The ad-hoc `require_admin` helper is gone. Admins and the system actor hold all of them; members hold none of these. Changing your own display name (`PATCH /auth/me`) needs no permission. `Permission` is now a real union of the graph and identity enums.

**The CLI takes the initial password from settings.** `IdentityCliSettings` (`MENAGERIST_IDENTITY_INITIAL_PASSWORD`, or a `menagerist_identity_initial_password` file in `/run/secrets`) is loaded only by the `identity` CLI and is not part of the server settings; the hidden, confirmed prompt is the fallback. A file is preferred because an environment variable appears in `docker inspect` and process listings.

**Readiness deliberately does not carry setup state.** A server with no administrator is healthy: the orchestrator should not restart it, and `/health/ready` should stay a statement about dependencies. Instead the lifespan logs one WARNING per worker at start ("No administrator exists yet: open /setup or run `menagerist identity create-admin`"); an unreachable database skips the check. This closes the earlier open idea of a readiness `warn`.

**Smaller changes made with it:** `users.last_login_at` records the last successful sign-in (not failures or session use) and is shown in Settings > Users and `identity list`; media content and thumbnails now answer `Cache-Control: private, no-cache` instead of a year-long `immutable`, so every response passes the ownership check before a 304; the Swagger UI assets are pinned to an exact version with Subresource Integrity hashes.

---

## Security fixes after the Stage 1 review (2026-10-12)

Fixes for the authentication security review (`.superpowers/sdd/2026-10-10-multi-user-stage-1/review-security-auth.md`). No schema change and no new migration.

- **A password change voids a sign-in in flight.** `Authenticator` now returns the stored hash the password matched (`VerifiedIdentity.credential_hash`); `SignIn` locks the row to start the session and refuses with the generic invalid-credentials error if the hash differs. Hashing still runs outside any transaction. Disabled and missing accounts were already re-checked.
- **One process-wide cap on hashing.** `BoundedPasswordHasher` wraps the hasher in the composition root with a semaphore sized by `MENAGERIST_IDENTITY_PASSWORD_HASH_CONCURRENCY` (default 2, minimum 1). Every scrypt hash and verify (sign-in including the decoy, change, reset, create, setup, the CLI) goes through it, so a flood queues instead of allocating about 32 MiB per request. Waiting calls hold a worker of the default thread pool; that is acceptable because only password work and small file operations use it.
- **Attempts are reserved, not recorded afterwards (replaces the overshoot cost above).** `SignIn` and `ChangePassword` count the attempt atomically (the same single upsert, now `RETURNING` the counter) and commit before verifying. An attempt whose count is over the limit is refused with the existing 429 and `Retry-After` without being checked (a decoy hash still equalises sign-in timing). A correct password clears the username (or user id) counter and gives the address's attempt back (`release_attempt`, matched on the window it was counted in), so success still never counts against the address; a correct password that leads nowhere (disabled account, refused new password) gives back every counted attempt. Parallel guesses against one username can therefore never have more than the limit checked, whatever addresses they come from. Refused attempts stay counted on both keys, which does not extend a fixed window.
- **Admin reset and unlock clear the password-change counter** (the user id key) as well as the username counter.
- **An account is locked while either counter is** (added 2026-12-30): the username one or the user id one, until the later ends. The Users page, its `locked` filter, `menagerist identity account list --locked` and the Status page all use this one rule (`sign_in_locks.account_lock`). `GET /api/v1/users/locks` counts the locks that belong to no account (unknown names, client addresses and remembered browsers) with when the first and last end, never naming one, as the counters are hashes.
- **Cross-site guard on the public POSTs.** `POST /auth/setup` and `/auth/login` have no session, so the CSRF token cannot protect them, and the default CORS `*` let any page run first-run setup. A `refuse_cross_site` dependency (next to `verify_csrf`) answers 403 `cross_site_refused` when `Sec-Fetch-Site` is `cross-site`, or an `Origin` is present that is neither the request's own origin (scheme and host as seen after the trusted-proxy wrapper) nor a listed `MENAGERIST_API_CORS_ORIGINS` entry; `*` there never makes a cross-site request acceptable. Requests with neither header (curl, the CLI, tests) pass. The `cors_origins` default is unchanged and is for the owner to decide. Behind a TLS-terminating proxy that is not trusted, the scheme seen is `http`, so the `Origin` check refuses the browser until `MENAGERIST_API_TRUSTED_PROXIES` is set.
- **Failed sign-ins and lockouts are logged** as warnings `sign_in_failed` and `sign_in_throttled` with the client address and the first 12 hex characters of the username throttle key. The raw username is never logged because people sometimes type a password into that box.
- **Documented, not changed:** every client behind one proxy or NAT shares an address counter, so 20 failures lock them all (set `MENAGERIST_API_TRUSTED_PROXIES`); `MENAGERIST_IDENTITY_COOKIE_SECURE=true` behind a TLS-terminating proxy. The CLI still reuses a configured initial password for resets and there is no idle timeout; both are the owner's call.

---

## Security fixes after the Stage 1 review, second batch (2026-10-12)

Fixes for the leak and isolation reviews (`review-security-leaks.md`, `review-security-isolation.md`) and the owner's decisions on the open items from the first batch. No schema change and no new migration.

**Owner decisions**

- **CORS is same-origin by default.** `MENAGERIST_API_CORS_ORIGINS` now defaults to empty: the API serves the SPA and Vite proxies `/api`, so nothing needs cross-origin access. A separate frontend lists its origin; `*` is still accepted when set explicitly and is documented as not recommended. The cross-site guard on sign-in and setup was already written for an empty list. This supersedes "the `cors_origins` default is unchanged" above.
- **Attribute purges answer 204.** `PurgeNodeTypeAttribute` and `PurgeEdgeTypeAttribute` return nothing and the routes answer 204 No Content; the all-users count is only logged. The count was an oracle for how many items other people hold with a field, and an administrator has no special view of other people's content. `AttributePurgeResponse` is gone.
- **`identity reset-password` always prompts** (hidden, confirmed), unless `--from-settings` is passed, which reads `MENAGERIST_IDENTITY_INITIAL_PASSWORD` or the secret file as before. `create-admin` still uses the settings first and then the prompt. A bootstrap password that stays in `.env` or a secret file is therefore never applied silently to someone's account. This supersedes "the CLI still reuses a configured initial password".
- **Idle session timeout, with the absolute cap.** `MENAGERIST_IDENTITY_SESSION_IDLE_HOURS` (default 0, off; whole hours otherwise) ends a session unused for longer than that. `Session.is_idle(now, limit)` is checked in `GetCurrentUser` next to expiry, against `last_seen_at` (recorded at most once a minute, so any whole hour is accurate). An idle session is handled exactly like an expired one: 401, row removed. `MENAGERIST_IDENTITY_SESSION_TTL_HOURS` stays the hard cap whatever the activity. This supersedes "there is no idle timeout".
- **Two levels of version and readiness information.** The public `GET /api/v1/system/version` returns only `{name, current_version}` and the public `GET /api/health/ready` returns only `{"status": "pass"}` (200) or `{"status": "fail"}` (503), with the same `application/health+json` type; a warning still counts as ready. The commit, branch, build time and migration head (`GET /api/v1/system/version/detail`) and the per-check measurements (`GET /api/v1/system/health/ready/detail`) need the new permission `system:diagnostics:read`, held by administrators and the system actor (`SystemPermission` in `system/application/permissions.py`, `GetVersionDetail` and `GetHealthReadyDetail` are `AuthorisedQueryHandler`s). Liveness is unchanged. Container health checks, `scripts/healthcheck.py` and Playwright's `webServer` look at the status code only. The failing-check `output` is a fixed `check failed`; the real error is logged with the request id. The probes stay at `/api/health` and `/api/health/ready` (no session, so orchestrators and the Docker healthcheck keep working); every other system route lives under `/api/v1/system` (the public `version` on the unauthenticated v1 router, the diagnostics on the session-protected one), so the root `/api` holds probes only. The old `/api/version`, `/api/version/detail`, `/api/health/ready/detail` and `/api/browser-check` paths are gone (2026-10-23).
- **HSTS is not sent by the app.** It cannot know it is reached over HTTPS, and a wrong header is hard to undo. The deployment notes in README and CONTRIBUTING recommend it at the TLS-terminating proxy, with Caddy and nginx lines.

**Leaks**

- **Upload bodies are bounded before they are parsed.** FastAPI reads and spools the whole multipart form before any dependency runs, so an anonymous client could fill `/tmp`. `UploadLimitMiddleware` (pure ASGI, innermost) guards `POST /api/v1/media` and `/api/v1/media/attachments`: a `Content-Length` over `MENAGERIST_MEDIA_MAX_UPLOAD_SIZE` plus 64 KiB of multipart overhead is answered 413 problem+json without reading the body, and a body with no length is counted as it arrives and cut off past the limit. FastAPI turns any error raised while reading the form into a 400, so after the cut-off the app is told the client disconnected and its answer is replaced by the 413. The check runs before authentication on purpose. The limit still applies to the file itself in `storage.store`. Granian closes the connection as soon as a reply is complete, so a reverse proxy still writing the unread body saw a broken pipe and answered 502 instead of relaying the 413 (15 to 40% of over-limit uploads through nginx, Caddy and Traefik). After the reply goes out, whenever the body was not fully read (the 413 paths, or any early answer such as a 401), the middleware reads and discards the rest, like nginx's `lingering_close`. The drain is bounded to 256 MiB and 30 seconds so an anonymous client cannot hold a worker by declaring a huge body and trickling it; a backup archive larger than that is still cut off, which is the rare case worth not paying for.
- **Decompression bombs are refused.** `PillowImageProcessor` sets a 40 megapixel limit (`MAX_IMAGE_PIXELS`); Pillow's warning band and error band both raise the new `ImageTooLargeError` (a validation error, 400). `StageMedia` deletes the staged file before re-raising, `RegenerateThumbnails` skips such an asset, and both run the decode in `asyncio.to_thread` so it does not block the event loop. Not a configurable setting. Other formats above 40 megapixels are refused rather than stored without a thumbnail. A JPEG is allowed up to 300 megapixels (`MAX_JPEG_PIXELS`) because its thumbnail is decoded at 1/2 to 1/8 scale with `Image.draft`, so phone photos above 40 megapixels are accepted; the original is stored untouched.
- **500 and 422 bodies no longer echo.** A non-domain exception answers a fixed `Internal Server Error` / `An unexpected error occurred.` and is logged with its traceback and the request id. A failed example install therefore no longer names its cause in the response (the log has it). `RequestValidationError` has its own handler: problem+json with the same `detail: [{type, loc, msg}]` list the web client already reads, minus FastAPI's `input` and `ctx`, so a rejected password is never sent back.
- **Client file names are neutralised in logs** (`shared_kernel/log_safe.loggable`: control characters escaped, 100 characters at most) in `StageMedia` and `UpdateMedia`.

**Isolation**

- **Example-pack removal no longer races item creation.** Removing a pack's item type used to check "in use" in one transaction and delete (clearing the type on everyone's items) as the system actor in another. It now runs `DeleteUnusedNodeType`: one transaction that takes an exclusive row lock on the type (`NodeTypeRepository.get_for_removal`, `SELECT ... FOR UPDATE`), re-checks use across all people, and soft-deletes only if no item uses it, otherwise raising `NodeTypeInUseError`, which the pack target reports as the existing "kept, still in use". `CreateNode` and `UpdateNode` read the type with `get_by_slug(..., guard_item_write=True)`, a key-share lock that conflicts only with that exclusive lock (never with ordinary type edits), so an item written meanwhile makes the removal refuse, and a removal in progress makes the writer wait and find the type gone. It never clears a type on anyone's items. Relationship types were already re-checked inside `DeleteEdgeType`.

**Accepted for Stage 1, not changed**

- Creating private content with a new type name publishes that name as a shared item or connection type, and promoting a field copies its definition (and option lists) into the shared type. Types are shared vocabulary; a per-person vocabulary is a Stage 2 option.
- The example-pack "still in use" and "shared" answers can reveal that other people use a shared type. This follows from the all-people in-use check and is accepted.

---

## Cross-site guard trusts `Sec-Fetch-Site`, and proxy problems are visible (2026-10-13)

Behind a TLS-terminating proxy that was not in `MENAGERIST_API_TRUSTED_PROXIES`, every sign-in was refused: the app rebuilt its own origin as `http://host` while the browser sent `Origin: https://host`.

- **`Sec-Fetch-Site` decides first.** `cross-site` is refused, `same-origin` is accepted. Page script cannot set the header and every current browser sends it, so this does not depend on the proxy. The same approach is used by Go's `net/http` cross-origin protection. The header's specification is still a W3C working draft.
- **The `Origin` comparison stays as the fallback** (header missing, `same-site`, `none`, or any other value), with the full origin including the scheme, not only the host: stricter than Go's host-only fallback. An old browser behind an untrusted proxy still needs the proxy configured. A configured CORS origin is still accepted there; `*` is not.
- **A malformed `Origin` is refused** (it used to raise in `urlsplit` and answer 500).
- **Refusals are logged** with the claimed and seen origins and `Sec-Fetch-Site` (client text goes through `loggable`).
- **Misconfiguration is surfaced, never enforced.** `app.platform.proxy_signals` keeps only times (bounded, one hour) for two signals: forwarding headers from a peer outside the trusted list (noted by `ProxyHeaderObserver`, outside Granian's wrapper, so it sees the real peer) and a same-origin request whose `Origin` differs from the one the app saw. The first sighting of each per hour is logged as a warning with the fix, and `ProxyConfigurationCheck` reports a `warn` for `proxy:configuration` on the admin-only `/api/v1/system/health/ready/detail`. It never fails readiness: a configuration problem must not take the instance out of rotation, and a warning still counts as ready. The counts are per process.
- **Not chosen:** an explicit public-URL setting (stricter, but every proxied install would have to set it), a host-only fallback, and trusting every proxy by default (it would let anyone reaching the container spoof the address the sign-in throttle uses).
- **HSTS** stays at the proxy; the README now asks for it, because the guard now relies on the browser's own headers.

## Optional links between example packs (2026-10-14)

**Decision:** pack format version 5 lets a pack declare `links` to another pack (`with`, `from`, `to`, `type`). A link is an ordinary connection that is made once both packs are installed, whichever was added second, and removed when either goes. Removal is never blocked; this is the difference from an add-on (`requires`), which cannot exist without its base and blocks the base's removal. Authors choose: `requires` for content that cannot exist without the other pack, `links` for connections that are only nice to have.

**Shape:** the relationship type of a link is one the declaring pack defines (it exists whether or not the link ever applies); at least one end is `<with>:<ref>`. The catalogue checks at load that the `with` pack exists and defines every item a link names. Links take no part in the dependency cycle check.

**Recording:** a link is a `connection` record in the declaring pack's installation with ref `link:<with>:<n>` (`n` is its index in `links`). `Installation.record_late` records after the install finished, which `record` refuses. No new table or migration.

**Applying:** after a pack finishes installing, `apply_links` runs for that person's own installations only, for the pack's own links whose partner is installed and for other installed packs' links that point at it. A link is skipped, quietly, when an end is gone or no longer owned by its pack, when it was already applied, or when a connection of that type already joins the two items (so a kept link, or one the person made, is never duplicated). A target error is logged and skipped; it never fails or rolls back a pack that is already installed. `InstallResult.linked` and the API's `linked` count what an install made, in either installation, and the pack's own `created` counts stay about its own content.

**Removal:** removing a pack first settles the links other installations of the same person recorded `with` it (removed, or kept if edited), then removes the pack as before. Its own links are ordinary owned connections and go with it. A kept link keeps the item it touches under the existing "has your connections" rule.

**Content:** Music declares the four "Soundtrack of" links to Movies, with the relationship type `music-soundtrack-of`; the `soundtracks` add-on is gone (nothing had been released, so no migration). Ids in an existing development database's `soundtracks` installation just stop being listed, and its connections stay as the person's own.

**Known limit:** two installs running at the same instant could both try the same link. The skip-if-exists check makes a duplicate unlikely but does not rule it out; accepted.

**Not chosen:** a separate link-set record per pack pair (a new table and a second place for the UI to look) and a hidden generated add-on per pair (add-ons block removal of their base, the opposite of what links are for).

## The condition tree is the only stored form of a search (2026-10-15)

**Decision:** a search is one JSON condition tree: `{v, where, sort}`, with `where` a group (`and`, `or`, `not`) of conditions (text, type, favourite, tag, field, date). `v` is the format version, currently 1. The JSON is parsed into frozen domain types (`graph/domain/query.py`) and nothing else is stored or sent. The URL (`?f=`, base64url of the JSON) and, later, smart collections hold the same tree; a text syntax would be a parser and printer over it, not a second format.

**Limits:** depth 4, 50 conditions, text values of 200 characters. A condition that names a field the item type no longer has (deleted or archived) is not an error: it matches nothing, and the response lists it under `warnings` with its path so the page can mark it. A wrong operator for a field, a bad operand or a broken tree is a 400 naming the JSON path of the first bad condition.

**Why:** one form means the builder, the link, the API and saved collections cannot drift, and old links keep working because the version is in the data. Warning instead of failing keeps a shared link or a future saved collection usable after someone edits an item type.

**Not chosen:** storing a text syntax (it would need a parser on every read and a migration on every grammar change) and failing the whole search on a stale field (a saved search would break when a field was removed).

## Search is separate from the list, and pages by keyset on the sort values (2026-10-15)

**Decision:** `NodeRepository.search` and `search_count` sit beside `list` and `count` instead of adding a query parameter to them. `list` and `count` keep their plain-filter contract and `GET /node` is unchanged; `POST /node/search` takes the tree. Paging is keyset on `(sort values, id)`, nulls last, ties broken by id. The cursor is opaque base64url JSON. An offset would make deep pages slow and unstable while items change.

**One meaning, two engines.** The Python evaluator (`query_eval.py`, used by the in-memory adapter) is the reference semantics; the SQL compiler (`query_sql.py`) must agree with it. One scenario table in `test_node_search.py` runs against both adapters, and a new rule is added there first.

**Capped total.** The count is the slowest part of a search, so the response total stops at `TOTAL_CAP = 1000` and says `total_capped` when it stopped; the page shows "1,000+ items". An exact total of a large result is not worth seconds of waiting.

**Indexes.** Migrations add GIN indexes on `attributes` (`jsonb_path_ops`) and `tags`, trigram indexes on name, description and `attributes::text`, and four sort indexes on the owner plus the sort key: name ascending, name descending, created and updated. The descending timestamp indexes were left out: ties are rare and Postgres reads the ascending index backwards with a small incremental sort. Each extra btree costs a little on every write, and every update touches the `updated_at` index (it can never be a heap-only update). That is the price of 12 ms pages instead of seconds.

**Free text.** A text condition first narrows candidates with a trigram prefilter on name, description and `attributes::text`, then applies the exact check. The prefilter is a superset of the exact match (a table of 66 queries against 32 values pins that), and is skipped for queries it cannot serve safely: under three characters, or containing a double quote, a backslash or a control character. `unaccent` maps eleven other characters (U+02BA, U+201C, U+201D, U+201F, U+2033, U+301D, U+301E, U+FF02 to a double quote; U+2216, U+FE68, U+FF3C to a backslash), which JSON escaping would hide from the prefilter, so they skip it too. A test scans every Unicode code point against the real `unaccent` and fails with the code point if Postgres ever maps another character to a quote, a backslash or a control character. `SET LOCAL jit = off` is issued for text queries only (not app-wide): JIT compilation added about 0.8 s to a 70 ms query and helps nothing else we run.

**Measured** (100,000 items, one local Postgres, 51-item pages, eight timed runs each):

| Search                                    | Before          | After        |
| ----------------------------------------- | --------------- | ------------ |
| Sort by name, first page                  | 2,189 ms        | 12 ms        |
| Sort by name, deep page                   | 2,253 ms        | 15 ms        |
| Sort by created or updated, first page    | not measured    | 11 to 12 ms  |
| Text "alien", page                        | 824 ms          | 70 ms        |
| Text "alien", count (1,000 matches)       | 13,949 ms       | 52 ms        |
| List `?q=alien` (`GET /node`)             | 654 ms          | 59 ms        |
| Rating, descending                        | 450 ms          | 255 ms       |
| "director 42" within a type, page / count | 433 / 10,472 ms | 487 / 476 ms |

The "after" counts above are the uncapped counts; the API now stops counting at 1,000, which took the no-filter count from 62 ms to 4 ms.

Other pages (id order, type, containment filters, tags) were already 10 to 25 ms. At 10,000 items every page was under 60 ms except sort by name (217 ms before) and text (759 ms before).

**Known limits:** sorting on a field (rating) still scans. A free-text query with many candidates still pays for the exact check ("director 42" within a type, about 500 ms at 100,000 items). The Python fold (`text_match.fold`) and Postgres `lower(unaccent(...))` disagree on 878 characters of the Basic Multilingual Plane: letters `unaccent` transliterates without a combining mark (Æ, Œ, Ø, Ł, Đ, Þ, Ð, ı, Ħ, Ŧ, Ŋ, ĳ and their lower-case forms) and symbols such as ©, ½, « and ». Only the in-memory adapter, and so only tests, see the difference; `sort_key` also uses `lower` rather than `casefold`, so ß sorts differently there (the same difference existed before search).

Further known limits, left as they are for now:

- LIKE wildcards are escaped before `unaccent` folds the pattern, so fullwidth `％`, `﹪` and `＿` become wildcards and `＼`, `﹨` and `∖` become escapes in the text condition, field `~` and `GET /node?q=`. False positives only; the fix is to escape after folding, in SQL.
- The search cursor appears in a DEBUG log line (`searching nodes`); at DEBUG the SQL echo logs the same bound values anyway.
- `postgresql_ops` on the three trigram expression indexes in `models.py` is ignored when the models compile; the migrations are authoritative, and nothing builds the schema from the models.
- For a schema property without an explicit `x-menagerist.kind`, the backend infers fewer kinds (text, choice, date, number, boolean, multichoice) than the frontend, so a hand-made type can offer an operator the server rejects with a 400. Every schema the editor or a pack writes carries an explicit kind.

**Values the database cannot hold.** The parser rejects NaN, infinities, numbers outside the float8 range and text with lone surrogates with a 400 (`InvalidQueryError`), and reads only plain ASCII digits in relative and partial dates. A date operand must be `YYYY-MM-DD`, because stored dates are compared with it as text. A stored number outside the float8 range is treated as the wrong type (no match, sorts last) by both adapters, so one bad value never errors a whole query. A condition whose field, or a field it references, is gone is listed in `ResolvedQuery.stale` and matches nothing, whatever other conditions name the same field.

**`EXPLAIN` findings:** containment forms (choice, yes/no, multi-choice, tags) and name or description trigram searches use the GIN indexes, though at 20,000 items the planner prefers the owner index until a condition is selective. Number, date and partial-date comparisons, and sorting on a field, scan. That is acceptable at the sizes expected and is the first thing to measure if search feels slow; an expression index per hot field is the next step.

## Operators per field kind are one shared table (2026-10-15)

**Decision:** which filter operators each field kind supports lives in `shared/contracts/query-operators.json`. The backend table (`KIND_OPERATORS` in `field_kinds.py`) and the frontend table both have to equal it, and both test suites read the file.

**Why:** the backend has no field-type descriptors of its own (those exist only in the frontend registry), so there is nowhere on the server to declare operators per type. A shared fixture is the same device as the existing regex conformance file: it fails whichever side changes alone. The query shapes fixture (`query-shapes.json`) does the same for the structure of a tree, and `query-kinds.json` for the kinds that can compare with another field or be sorted on, and the operators that take no value.

**Not chosen:** a backend `FieldTypeDescriptor` (a second registry to keep in step with the frontend one) and generating one side's table from the other at build time (it hides the drift until the build).

## `not_in` is the type-scoped complement of `in` (2026-10-16)

**Decision:** a field condition can use `not_in` ("is not one of") wherever `in` is offered: text, link, email, phone and choice. It takes the same value as `in` (a list of 1 to 50 operands, each text up to 200 characters) and is parsed by the same code. It matches items of the condition's type for which `in` would not: the value is missing, of the wrong JSON type, or not in the list. Items of other types never match, exactly as for `!=`. Text kinds fold case and accents and a choice compares exactly, as `in` does.

**How:** `COMPLEMENT_OPERATORS` in `graph/domain/query.py` maps each complement to its positive form (`!=` to `=`, `not_in` to `in`). Both adapters evaluate the positive form and negate it inside the type check, so the two operators share one rule.

**Consequences:** a stale field still matches nothing under `not_in`, and so everything under a `not` group. On a table column, `not_in` means no row holds a listed value (as `!=` means no row equals), so an item with no rows matches. `not` over `not_in` within the type is `in`.

**Not chosen:** reading `not_in` as "every row is outside the list" for table columns (it would differ from `!=`) and an item-wide complement that also matched other types (it would differ from `!=` and make `or` across types surprising).

## Conditions on an item's own fields are addressed by key and kind (2026-10-16)

**Decision:** a field condition names either an item type (`type`) or a field kind (`field_kind`), never both and never neither. A per-item condition (`{"kind": "field", "key": "signed", "field_kind": "boolean", "op": "=", "value": true}`) applies to an item whose own `extra_schema` overlay declares that key with that kind and has not archived it. The value test is the existing one on `attributes[key]`. The change is additive, so there is no query version bump. Per-item conditions cannot use a table column (`sub_key`) or a field reference (`ref`), and there is no per-item sorting.

**Scope predicate:** `extra_schema IS NOT NULL AND extra_schema @> {"properties": {key: {"x-menagerist": {"kind": kind}}}}`, with archived fields excluded. The `IS NOT NULL` guard keeps the predicate from ever being NULL, so negating it is safe, and it keeps the predicate usable by the index. The check is on the item's own overlay, not on its type. The spec's claim that a per-item key cannot clash with a type key holds only per item: a `weight` field on a Game type and a Film item's own `weight` field are different fields, and the item's own overlay decides, so a type field can never match a per-item condition (the e2e test seeds a type with the same key and value to prove it). An item with no overlay never matches and never errors.

**Rulings:**

- **R14:** only fields with an explicit `x-menagerist.kind` are filterable per item, because `@>` containment needs the kind written down. Overlays made through the editor or by promotion always carry one; a field in an overlay made through the API without a kind is still found by text search only.
- **R15:** no stale warning. With no item declaring the field the condition just matches nothing, and the builder flags a key that is missing from the listing ("No item has this field.").
- **R16:** no table columns, field references or sorting per item.
- **R17:** the listing carries no option list, so a per-item choice or multi-choice field takes typed text in the builder. Adding options to the listing would remove the cost.

**Negation:** bare `not` around a per-item leaf is plain negation, as around a typed leaf, so it includes items that lack the field. Scoping comes from `!=` and `not_in`, which match only items that declare the field: "Signed != yes" never returns items with no such field.

**Index:** a partial GIN index `ix_nodes_extra_schema_gin` (`jsonb_path_ops`, where `extra_schema IS NOT NULL`) serves the containment test. `EXPLAIN` on the scope predicate shows a bitmap index scan on it when the condition is selective; a field most items declare may use the owner index or a sequential scan instead.

**Listing:** `GET /node/item-fields` returns the per-item fields in use as `{key, kind, label, count}`, one row per key and kind (the same key with two kinds gives two rows), for the actor's own items, archived fields excluded. It returns at most 200 rows, most used first and then by key. The label is the most common non-empty JSON Schema `title` in the group (ties by title), falling back to the key.

**Not chosen:** resolving per-item keys through the type (no type is involved) and a server-side stale-field warning (it would need a scan of every overlay on each search).

**Update (2026-11-15):** `field_kind` without `type` now means that key and kind on _any_ item: a type field or the item's own field. It may name a table column (`sub_key`), which reaches type fields only. The rule that a type field never matches a per-item condition is reversed on purpose. See "Field conditions across item types".

## Smart collections: a stored search, resolved through bridges (2026-10-17)

**Decision:** a collection has a `kind`, `manual` or `dynamic` (a smart collection). A smart collection stores a `definition`, the phase 1 condition tree (`{v, where, sort}`), as JSONB. The `collections` module treats it as opaque: it never parses or evaluates it. Members are not stored; they are whatever the search matches for the viewer, so they are always current.

**Rationale:** the query engine lives in `graph`, and the two modules must not import each other. Validation and resolution therefore go through ports that `entrypoints/api/shared/bridges/` implements over graph use cases, the same pattern as `ItemLookup` and `CollectionMembers`: `collection_definitions.py` (validate a definition and report warnings), `collection_items.py` (count matches, capped or exact) and `collection_members.py` (resolve a collection to a manual id set or a smart definition). Bridges now live in `shared/bridges/` and HTTP plumbing (middleware, conditional requests, problem responses) in `shared/http/`, so `shared/` keeps only authorisation and composition concerns. The access scope is applied last inside graph's repository, so a saved query never reaches another person's items, however it is reached.

**Rulings:**

- **R18:** the kind is fixed at creation. There is no manual-to-smart conversion; the data model would allow one later. Adding or removing items on a smart collection, and giving a manual collection a definition, are 409s (`CollectionKindError`); the kind is checked before the definition, so a manual collection given any definition (even a malformed one) is that 409, not a 400.
- **R19:** `GET /node?collection=<smart>` orders by id with the existing id paging and ignores the saved sort. The collection page runs `POST /node/search` with the stored definition so the saved sort applies.
- **R20:** a smart collection's `item_count` is the capped search count (`TOTAL_CAP`, 1,000) with an `item_count_capped` flag; cards and lists show "1,000+". `GET /collection/{id}/count` returns the exact, uncapped count (scoped to the caller, 404 for another owner's), and the collection page fetches it automatically in the background when the figure is capped, with a **Count exactly** retry if that request fails.
- **R21:** the definition is stored exactly as the client sent it once it parses and validates; nothing is rewritten, so relative dates stay relative. The parser rejects unknown keys (on the query, groups, every condition kind and sort keys) and names them with the path of the object, so what is stored is exactly what was validated; the browser decoder drops unknown keys, so only the server is strict. Before it reaches the checker, a definition over 32 KiB as JSON, nested deeper than 12 levels, or holding a NUL character, text that is not valid UTF-8 or a non-finite number is also refused. An invalid or over-limit definition is a 400 naming the path of the first bad condition. A definition stored before these limits that breaks them is shown as `definition: null` with a warning rather than failing the list. A definition that no longer validates when read (a field or type was removed) degrades to "matches nothing" plus warnings, never an error page.
- **R22:** `GET /node?collection=<smart>` keeps an exact `Total-Count`, as plain `GET /node` does. Only the collection card count is capped. Cost: an API client listing a huge smart collection through this route pays for an exact count; revisit by capping with a flag header.
- **R23:** collection slugs stay unique per owner, not global, so the id remains the canonical, always-resolvable form. Every `/collection/{id}` route accepts an id or a slug (scoped to the caller; another owner's slug is the same 404 as an unknown one), `PATCH` takes `slug` or `regenerate_slug` (both together is a 400), a taken slug is a 409, and a UUID-shaped slug, or one over 120 characters, is refused so a path segment is never ambiguous and the unique index row stays small. A concurrent rename onto a slug just taken is a 409 too (the repository maps the index violation). A slug change keeps no history: the old slug stops resolving, links by id keep working. The page replaces an id address with the slug (no extra history entry, and the query string and hash are kept). Collections only.
- **R24:** opening a smart collection is read-only. The search box, type select and ad-hoc filters narrow the results by ANDing onto the saved conditions and live in the address (`?f=`, `?q=`, `?type=`), so they can be shared and reloaded. A narrowed view can be saved as a new smart collection or, after a confirmation, overwrite the collection's definition; **Edit conditions** has explicit Save and Cancel. Both save actions are disabled with a reason when the combined tree exceeds the depth or condition limits or the text exceeds 200 characters. The saved definition is never edited implicitly.

**ETag:** a manual collection's ETag extra is its item count, unchanged. A smart collection's is `count:capped:hash`, the capped count, the capped flag and a hash of the sorted warnings, because `updated_at` does not move when items start or stop matching. Above the cap the body and ETag stay the same. `If-Modified-Since` is skipped for smart collections (only `If-None-Match` can give a 304); `Last-Modified` is still sent and `PATCH`'s `If-Unmodified-Since` is unchanged.

**Parameter ceiling:** a manual collection used to filter the item list with an `IN (ids)` list, bounded by the 32,767 bind-parameter limit; it now binds one array (see "Collection, media, description and name conditions"). A smart collection is resolved by the search engine and counted in SQL, with no id list, so it has no such ceiling.

**Known limits:**

- The in-memory `count_matching` does not evaluate conditions; it counts every live item. Tests that need real counts for a smart collection use the Postgres bridge tests.
- The definition checker runs as `SYSTEM_ACTOR`, because validation needs the item types and not an owner's data; the scope is still applied to every count and listing.
- Fixed in the frontend: the collection page addresses every call by id once the collection has loaded, so the ETag cache (keyed by path) holds one entry per collection and definition saves carry `If-Match`.
- "Save as new, linked to this collection" was built with the "in collection" condition (2026-10-23).
- Not chosen: converting a collection between kinds, a slug history, and an in-process cache for the exact count (to add only if a benchmark shows the need).

## Device details captured at sign-in, frontend labelling with bowser (2026-10-17)

**Decision:** Sessions store `user_agent` (truncated to 256 characters), `client_ip`, `client_platform` (truncated to 64 characters), and `client_mobile` captured once upon session creation. The API returns these raw values, and the frontend derives user-facing labels ("Firefox on Linux", "Chrome on Windows") using `bowser`.

**Rationale & Key Choices:**

- **`bowser` over `ua-parser-js`:** `bowser` is licensed under MIT, making it fully compatible with Menagerist's Apache 2.0 licence. `ua-parser-js` 2.x is licensed under AGPL-3.0-or-later, which is incompatible with Apache 2.0 and excluded from this project.
- **Client Hints for platform and mobile:** Low-entropy Client Hints (`Sec-CH-UA-Platform`, `Sec-CH-UA-Mobile`) are sent by default over HTTPS and localhost without requiring an explicit `Accept-CH` opt-in. Because Chromium freezes OS versions in user-agent strings, Client Hints provide the accurate source for platform and form-factor hints. Browsers that do not send Client Hints (Firefox, Safari) fall back to `bowser` user-agent parsing.
- **No fingerprinting:** Canvas, font, audio, or hardware fingerprinting and high-entropy Client Hints (such as device model) are intentionally avoided to respect user privacy and avoid brittle heuristics.
- **Sign-in address only:** Tracking the latest IP address on every request would require a database write on every single authenticated request, adding write contention and unnecessary tracking. Recording only the address at sign-in keeps request overhead minimal while providing sufficient device context.
- **Current device protection:** Ending one's own current session through the devices API is refused with a 409 Conflict. Sign-out has its own dedicated flow that also clears authentication cookies and prevents accidental lockouts.

**Not chosen:** Parsing user agents on the backend (adds runtime dependencies and container bloat when the frontend can resolve labels on display) and tracking latest IP addresses per request (adds database write amplification and privacy degradation).

## Backend tests run in parallel with pytest-xdist (2026-10-18)

**Decision:** `poe test-backend` and `poe test-backend-integration` (hence `test-backend-all` and `coverage`) run with `-n auto --maxprocesses=6 --dist loadscope`. `pytest-xdist` is added to the backend dev dependency group. The flags are in the `poe` tasks, not in `addopts`, so targeted and IDE runs stay serial; `-n 0` or `PYTEST_XDIST_AUTO_NUM_WORKERS` changes the worker count.

**Rationale:**

- **Small dependency:** `pytest-xdist` (with `execnet`) is dev-only, pure Python, adds nothing to the Docker image and falls under the existing Renovate "python dev dependencies" group. The suite takes roughly 10 minutes serially (3,780 unit and 586 integration tests), which is the main cost of every `poe coverage` run.
- **`loadscope`:** it keeps a module's tests on one worker, which protects module-scoped fixtures and the Postgres state a module builds up. `worksteal` measured the same on two cores (unit 421 s against 426 s), so the safer option wins.
- **One container per worker:** the session-scoped `postgres_container` fixture already runs once per worker process, so each worker gets its own container, database and migrated schema. Nothing hard-codes a database name, port or shared path, and the worker cap bounds the number of containers.
- **Coverage:** pytest-cov combines worker data; per-layer totals before and after match to the decimal (domain, application and shared kernel 100.00%, adapters 98.62%, platform 94.43% combined).
- **Measured on 2 cores (`nproc` = 2):** unit 610 s serial, 426 s parallel (1.43x); integration 506 s serial, 373 s parallel (1.36x). Unit tests are CPU-bound, so two cores cannot do much better; integration is partly waiting on Postgres. Six workers on six real cores should scale closer to linearly for the unit suite, plausibly 3x to 4x (an estimate, not a measurement).

**Consequence:** the unit suite ran in parallel four times with no failures. The integration suite failed once in four parallel runs: `test_adding_twice_stores_one_row` counted every row in `collection_members`, which other modules sharing the worker's database had left committed, so it only passed when it ran before them. It now counts the rows of its own collection. This is the only test that needed fixing. New tests must not depend on module order or write to fixed paths, ports or database names. Each integration worker holds a Postgres container, so memory use grows with the worker count.

**Update (2026-10-18): configurable workers and a faster frontend suite.**

- `--workers N` (`-w N`) on `poe test-backend`, `test-backend-integration`, `test-backend-all`, `test-and-status`, `coverage` and `test` (also `test-frontend`) sets the worker count. Backend default `auto` (one per CPU), `0` serial; the `--maxprocesses=6` default was dropped, so a many-core machine may want `-w 4` because each worker starts a Postgres container. `test-backend` is now a `cmd` task (it was `shell`) so the value expands without interpreter-specific syntax. `test-frontend` passes it to vitest as `--maxWorkers` only when given.
- **Vitest `isolate: false`, adopted for files that are safe to share.** Measured on 2 cores (1,684 tests, 70 files): default 206 s (`--maxWorkers=1` the same, so the default is already one worker here), `--pool=threads` 216 s, `isolate: false` for every file 27 to 31 s but with 73 to 90 failures. The failures came from module state shared between files: `registry.test.ts` cleared the field-type registry that other files rely on (fixed by restoring it in `afterAll`), and files using `vi.mock('$lib/api/client', ...)` leaked their mock into other files through cached modules (not fixable per test). So `vitest.config.ts` runs two projects: files that call `vi.mock`, `vi.doMock`, `vi.stubGlobal`, `vi.stubEnv`, `vi.resetModules`, `vi.useFakeTimers` or touch `globalThis.` (found by scanning the test sources) stay isolated, and the rest run with `isolate: false`. The suite then takes about 67 s (five runs: 67, 68, 67, 68 and 77 s), always 1,684 of 1,684 passing. The `--pool=forks` default was not re-measured separately (it is vitest's default).
- **Consequence:** a test that changes module-level state in a shared file must restore it; tests that mock or stub globals are routed to isolation automatically by the scan.

---

## Direction: roles as data, implied permissions

**Direction (2026-10-10), not built:**

- Permissions stay fixed in code, per module, as enums. Each module declares an `IMPLIES` catalogue (holding one permission also grants others) and the grant is expanded to its transitive closure when an actor's permissions are loaded. Grants only; there are no denies. _Superseded 2026-10-22: the catalogue is now an `implied()` method on each enum; see "Content permissions as enums with `implied()` (2026-10-22)"._
- Roles become data later: a roles table where admin means everything, member means a default set, and people can define their own roles. That replaces the `Role` enum and `MEMBER_PERMISSIONS`.
- Resource-specific access (sharing grants on a particular item or collection) is not a role permission. It is deferred to Stage 2 and goes through `AccessPolicy`.

---

## Follow-ups: accounts and ownership

Open items from Stage 1; none is scheduled.

- **A universal `handle`/`_handle` template for all use cases** _(done 2026-10-22: every use case has a final `handle` and implements `_handle`, with `self.scope(actor)` for content)_; a single place for a future activity log is still open.
- **Combined Authorised and Scoped handlers** when one use case needs both. Example: Stage 3 public-link creation needs a permission gate and an owner scope.
- **Per-person favourites** _(done 2026-11-04: see "Favourites belong to a person")_.
- **Make the owner columns NOT NULL** (items, connections, files, example installations) after every deployment has claimed its data.
- **Open idea, decided against (2026-10-11):** a readiness `warn` for "setup not completed" (see the 2026-10-11 entry).
- **Stage 2:** sharing, through a sharing `AccessPolicy` and a wider SQL scope.
- **OIDC and trusted-proxy sign-in** as further `Authenticator` adapters.

---

## Verified logical backups and portable user archives (2026-10-19)

Backups belong to a separate bounded context, with shared application use cases for CLI, API and future schedulers. A logical NDJSON snapshot works in the distroless image without adding PostgreSQL client binaries and supports owner filtering for user exports. Database adapters reflect the live schema so pre-migration snapshots can record the revision that actually exists. Sessions and sign-in attempts are excluded; user archives also exclude account credentials.

Archives and private staging files live on the persistent backup volume rather than the restricted `/tmp` tmpfs. Each member has a checksum, and instance archives have a separate compressed-byte digest. API uploads stream raw archive bodies without multipart buffering. Verification and revision checks precede restore writes; media compensation participates in the transaction so a failed restore leaves no partial database changes.

Instance restore is exposed through the CLI and a public first-run route guarded by the same setup lock as first-administrator creation. There is no authenticated live restore route. CLI user transfers require an explicit account UUID, use that account as the scoped actor and keep archives in a private owner namespace.

Automatic pre-migration backup was opt-in at first and became the default on 2026-10-22 (`MENAGERIST_BACKUP_BEFORE_MIGRATE=true`; set it to `false` to opt out), because a failed upgrade is the moment a restorable archive matters most. Both migration entrypoints take a verified archive only for an existing schema with pending upgrades; a backup failure stops DDL. `--no-backup` is the explicit opt-out. Pre-migration retention is separate from ordinary backup retention, and restoring an old archive requires a database at its recorded revision.

---

## CSRF protection from browser request headers (2026-10-20)

Supersedes the double-submit parts of the identity section (the readable `menagerist-csrf` cookie and `X-CSRF-Token` header) and of the interactive-docs entry (Swagger adding that header).

A cookie-name mismatch between frontend and backend made every signed-in unsafe request fail with 403 `csrf_failed`. Rather than align the names, the token is gone: `verify_csrf` now checks headers that browsers set themselves, and the session cookie is `SameSite=Strict`.

- **Rule.** A POST, PUT, PATCH or DELETE that carries the session cookie must come from the app's own pages. `Sec-Fetch-Site: same-origin` allows it and `cross-site` refuses it. Otherwise (`same-site`, `none`, or no header, as on plain-HTTP installs) `Origin` must equal the app's own origin as seen after the trusted-proxy wrapper; a missing, `null` or malformed `Origin` is refused. The check fails closed. Safe methods and requests with no session cookie are not checked. A refusal is 403 `csrf_failed`.
- **Why not a token.** Go's `http.CrossOriginProtection` and Datasette take the same approach and OWASP names Fetch Metadata as the primary signal. Double-submit can be passed by anyone who can plant cookies (a sibling subdomain, plain HTTP). It also removes the cookie name that had to be agreed between stacks. A session-bound token can be added later as an extra layer if OIDC with `SameSite=Lax` or a cross-origin cookie SPA ever needs it.
- **CORS plays no part.** CORS never carries credentials here, so a listed `MENAGERIST_API_CORS_ORIGINS` entry gets no extra trust for cookie requests (it still counts on the public sign-in and setup routes, which keep `refuse_cross_site`).
- **Removed.** The CSRF cookie, `X-CSRF-Token`, `MENAGERIST_CSRF_COOKIE_NAME` (a leftover value is ignored) and their frontend and Swagger plumbing. The Swagger page still sends same-origin credentials and strips the placeholder `Cookie` header, and now adds `Origin` to generated curl snippets (a forbidden header name for `fetch`, so only the snippet shows it).
- **Cost.** Scripts that use the session cookie must send `Origin: <the server's origin>`; API tokens (future) will avoid the cookie, and the check is then skipped for requests a bearer token authenticates. _Built 2026-10-23: see "Personal access tokens (2026-10-23)"._
- **Follow-ups.** A `__Host-Http-` session cookie with a strict reader and WebKit/Firefox e2e tests; tighter CORS lists and an open-CORS warning.

### Explicit CORS lists and an open-CORS warning (2026-10-21)

The CORS middleware names its methods (GET, POST, PUT, PATCH, DELETE), request headers and exposed response headers instead of `*`, so a preflight for anything else gets 400, and `ETag` and `Retry-After` are now readable by a listed origin. Credentials stay off, so this narrows what a listed site may ask for and does not change who can use a session. A test checks every route method and every header declared in the OpenAPI schema against the lists. `MENAGERIST_API_CORS_ORIGINS=*` logs a start-up warning and shows as a warn-only `cors:configuration` readiness check; it is a fixed setting, so it does not use the runtime proxy signals. `Authorization` joins the request headers when API tokens arrive.

### `__Host-Http-` session cookie and strict reader (2026-10-21)

Over HTTPS (a `Secure` cookie) the session cookie is `__Host-Http-menagerist-session`; over plain HTTP it keeps the plain name. The prefix makes browsers that support it (Chrome and Edge 140+, Firefox 143+) refuse a same-named cookie set by a sibling subdomain, a plain-HTTP page or page script. Safari does not enforce it yet, and a disguised name is not stopped by any browser, so the reader is strict too: exactly one cookie with the exact name, read from the raw `Cookie` headers, else no session. A duplicated cookie or a name that only matches once latin-1 spaces are trimmed (Starlette's own parser trims them and keeps the last duplicate) gives no session, so a tossed cookie can sign someone out but not in. `verify_csrf` reads the cookie the same way. Switching between HTTP and HTTPS means signing in again.

---

## Declared access stances behind one guard (2026-10-22)

_Superseded in part 2026-10-22: `Shared` is removed and `Content` now carries a permission; see "Content permissions as enums with `implied()` (2026-10-22)"._

**Decision:** every use case declares who may call it with `access = ...` (`Public`, `System`, `OwnAccount`, `Shared`, `Content`, `Requires(permission)`), and the final `handle` on the `UseCase`/`CommandHandler`/`QueryHandler` bases checks it through one `AccessGuard` before calling `_handle`. The guard also holds the ownership rules (`scope_for`, `assert_can_view/modify/delete`) that the `AccessPolicy` port held. The `Scoped*` and `Authorised*` bases, `AccessPolicy` and `get_access_policy` are gone. No behaviour changed for any caller.

**Rationale:**

- "Plain" handlers meant three things (public flows, own-account actions, the shared catalogue), and a use case could not need both a permission and an ownership filter through the bases. A deliberately open use case looked the same as a forgotten check.
- API tokens need "session only" and "grantable" as first-class ideas. With one guard, that changes one place, not every handler.
- Enforcement is by tests rather than the type system: an architecture test fails a concrete use case with no stance, and the `Public`, `System`, `Shared` and `Content` sets are pinned by name (the `Shared` pin is gone; see the 2026-10-22 entry), so widening access shows up in review. `Requires` is not generic over the permission type; a test checks that its permission is catalogued and belongs to the use case's own module.

**Choices worth keeping:**

- **`Shared` stance** (_superseded 2026-10-22: removed, those use cases are `Requires`_). Item types, connection types, presets and query validation are open to any signed-in actor. Making them `Requires(permission)` later is a one-line change per use case, done with the tokens plan.
- **`Content` and `Shared` carry no permission yet** (_superseded 2026-10-22: both now carry one and `MEMBER_PERMISSIONS` is the content set_). `MEMBER_PERMISSIONS` is empty and no scoped use case checked a permission, so one here would lock members out.
- **The anonymous actor is refused before any permission lookup** for every stance except `Public`, because `RoleAuthorisationAdapter` treats any non-admin, non-system actor as a member and a later non-empty member grant would otherwise reach it.
- **`System` is for background and CLI jobs** and admits only the system actor. `OwnAccount` refuses the system actor.
- **`Public` use cases still take the guard**, for one constructor shape.
- **`PermissionAwareRoute` documents only `Requires` stances** (_now `Requires` and `Content`_), and a test pins the set of documented operations, so the migration could not add or drop an OpenAPI permission.

**Tradeoff:** a stance is exclusive. A use case that needs both a permission and an owner scope (public-link creation in a later stage) has no stance for it yet.

---

## Content permissions as enums with `implied()` (2026-10-22)

**Decision:** every owned-content and catalogue use case now has a real permission, held by all members. Permissions are members of per-module enums deriving `PermissionEnum` (`shared_kernel/permission.py`), and each enum owns its implications in an `implied()` method; the central `IMPLIES` dicts are gone. `Content(permission)` and `Requires(permission)` both require a permission, and the `Shared` stance is removed (its use cases are `Requires`). 14 member permissions were added to the 16 admin ones, 30 in all, and `MEMBER_PERMISSIONS` is exactly that content set. No behaviour changed for any user, client or CLI command.

**Rationale:**

- API tokens need something to carry. A token holds a subset of permissions, so content access had to be expressed as permissions before tokens could be limited to "read only".
- An enum that owns `implied()` keeps a permission and its implications in one place, so adding a permission cannot forget the catalogue entry.
- Pins moved from "who is open" to "what each use case needs": `tests/architecture/test_permission_mapping.py` pins every use case's permission, the catalogue of 30 and that every non-admin permission is a member permission. `test_no_direct_ownership_checks.py` keeps ownership comparisons inside `AccessGuard`, so sharing later changes one place.

**Choices worth keeping:**

- **The strings are a public contract.** Permission strings appear in OpenAPI (`x-required-permission`), tests, and, since 2026-10-23, in stored token grants (see "Personal access tokens (2026-10-23)"), and soon in roles. They are never renamed. A permission that proves too coarse is split by making the coarse one imply the finer ones, which needs no data migration.
- **Coarse first.** The vocabulary is user-facing (`graph:item:*`, `graph:type:*`, `media:item:*`, `collections:collection:*`, `presets:preset:*`, `examples:pack:read|install`, `backup:own_data:export|import`), one read and one write per resource. Existing admin strings such as `graph:node_type:delete` keep their names. Each write or install implies its read counterpart.
- **Member grant equals the content set.** Members hold every content permission, so nothing changes for them; the permissions only bite once a token or a data-driven role holds fewer. Export, import and pack install are their own permissions so a "read only" token never includes them.
- **`Content` is the only stance that may call `scope()`.**
- **Composite use cases need every inner permission.** `UploadAndAttachMedia`, `PromoteExtraSchemaField` and `ImportUserArchive` call other guarded use cases; the tokens plan records the inner permissions.
- **One allow-listed exception:** `install_example_pack.py` still compares ownership directly until sharing lands.

**Tradeoff:** a permission per resource is a wide vocabulary to maintain, and a mapping pin means every new use case needs an edit in review. That friction is the point.

---

## Personal access tokens (2026-10-23)

_Supersedes the Phase 4 sketch in `docs/superpowers/plans/2026-10-20-api-tokens-and-permissions.md`; the task plan was `docs/superpowers/plans/2026-10-23-api-tokens.md` (both removed from the tree; in the `archive/initial-implementation` tag)._

**Decision:** a signed-in person can create personal access tokens (`mnst_<id>_<secret>`) that act as them with a chosen subset of their permissions, for scripts and for Swagger. Tokens live in the `identity` module (`ApiToken`, `ApiTokenRepository`, `ApiTokenGenerator`, use cases, SQL and in-memory adapters). The secret is shown once and stored as a hash. Personal access tokens were chosen over OAuth: a person issues a credential to themselves, which needs no authorisation server, consent screen or client registration. OAuth is added only if third-party apps appear; verification sits behind `get_current_actor`, so a second bearer format would not touch the guard.

**Intersection model:** `Actor.grants` is `frozenset[str] | None`; `None` means a session with no ceiling. `RoleAuthorisationAdapter.effective_permissions` returns the owner's permissions intersected with the token's expanded grants, so a token never exceeds its owner, loses a permission the moment its owner does, and an administrator's token holds no admin permission unless one were grantable. The guard and every use case are unchanged. Grant strings that name no catalogue permission add nothing.

**Session-only stances:** `OwnAccount` is refused for token actors (`RoleAccessGuard`), so a token cannot create, list, rotate or revoke tokens, change the password or manage devices. Those routes read only the cookie, so a request carrying a bearer header gets a 401 there. `Public` and `System` are unchanged.

**Rulings (R1 to R12) and their costs:**

- **R1 limits (settles Q5):** default lifetime 90 days, maximum 365, at most 20 active tokens per user, expiry mandatory, `last_used_at` written at most once a minute. Settings `api_token_default_days`, `api_token_max_days`, `api_tokens_per_user`. Cost: three values to tune.
- **R2 grantable set:** the content permissions except `backup:own_data:export` and `backup:own_data:import` (`TOKEN_GRANTABLE_PERMISSIONS` in `entrypoints/api/shared/authorisation.py`); no admin permission. A leaked token cannot mass-export or overwrite an account. Cost: widening is a one-line edit and a changed pin.
- **R3 revoke deletes:** the row is removed, as sessions are; a revoked and an unknown token are both a 401. Cost: no audit trail beyond log lines.
- **R4 password events:** `ChangePassword` and `ResetPassword` delete the user's tokens, so a password change signs out everywhere, tokens included. Cost: scripts need a new token.
- **R5 schemes:** only `Authorization: Bearer` is a token credential; another scheme is ignored and the cookie path runs. An empty or malformed bearer value is a 401.
- **R6 bearer is authoritative:** with a bearer header the cookie is never read, and a bad token never falls back to it. This lives in `get_session_token`, which returns `None` beside a bearer header, so every cookie-only route refuses such a request; that is what makes skipping CSRF for bearer requests safe.
- **R7 disabled or password-expired owner:** refused as for a session (401 `invalid_token` for a disabled owner, `password_expired` otherwise).
- **R8 composites:** a composite use case needs every inner permission, pinned by a table test (`UploadAndAttachMedia`, `PromoteExtraSchemaField`, `ImportUserArchive`). Cost: a token with only `graph:type:write` cannot promote a field.
- **R9 no `WWW-Authenticate`:** the error handler has no per-exception headers. Cost: strict RFC 6750 clients get no hint.
- **R10 no admin view:** administrators cannot list or revoke others' tokens; disabling the user stops them. Cost: a later `identity:token:*` permission.
- **R11 CORS:** `Authorization` is not in `CORS_REQUEST_HEADERS`; there is no cross-origin browser client. Cost: one list entry later.
- **R12 rotation, no extension:** expiry is never extended. `RotateApiToken` keeps the name and grants, issues a new secret and expiry, and deletes the old row at once, so it does not count against the limit. As built, an expired token cannot be rotated (404), grants the owner no longer holds are dropped, and it is refused if none remain. Create and rotate need the password and share the sign-in-style throttle.

**Changed in the build:** request and response fields are snake_case (`expires_in_days`, `last_used_at`), the repository convention; `grants` is `list[str]`, so an unknown or unheld grant is a 400 rather than a 422; `GET /api/v1/tokens/grants` lists what the caller may grant; the `api_tokens` table is skipped by backups (as `sessions`); and the access log carries `token_id`, never the header or secret.

**Not done:** an admin view of others' tokens (R10), `WWW-Authenticate` (R9), the CORS `Authorization` header (R11), OAuth or refresh tokens unless third-party apps appear.

**Changed later (#1779): tokens that never expire.** R1's mandatory expiry now has one exception, off by default: with `api_token_never_expires_allowed` set, a token may be made or rotated with `never_expires: true`, which leaves `expires_at` null, so it works until revoked (meant for a Metrics only token a Prometheus scrape uses). It is a separate deployment setting rather than a `never` value of `api_token_max_ttl`, which stays a typed duration and still caps every dated token. `GET /me/tokens/grants` also returns the default and longest lifetime and whether never is allowed, so the form offers only what the server accepts. When the setting is turned off again, the expired-credential job gives each never-expiring token an expiry of the longest lifetime from then and records `expiry_limited_at`, so nothing stops at once, the owner sees why the token now expires, and switching the setting off actually limits what is out there. Cost: a token that never expires is only as safe as where it is kept, which the form says beside the choice.

**OpenAPI documentation:**

- **Bearer is documented from behaviour.** `PermissionAwareRoute` derives the bearer scheme from `get_current_actor` and `TOKEN_GRANTABLE_PERMISSIONS`: a `Requires` or `Content` route accepts a token only if its permission is grantable, so admin-only, token-management and account routes list the cookie scheme alone. The planned per-permission flag was not needed. Swagger's Authorize dialog has a "Browser session" block and an API token block; the banner distinguishes session, token and both by calling `GET /api/v1/me/permissions`.
- **Central error components.** `entrypoints/api/openapi_responses.py` adds shared `ProblemDetail` and `ValidationProblem` schemas and `components.responses` for 401 (with `invalid_token` where a token is accepted), 403, 404, 422 and 500, all `application/problem+json` with named examples. A route's own `error_response(...)` entry always wins.
- **Every error example must match its status** (`status` equals the response code, `type` from the exception's `problem_type`, a route-specific `instance`, no placeholders). `tests/entrypoints/api/test_openapi_response_examples.py` enforces it for every operation, so a new route needs accurate descriptions and examples.

**Tradeoff:** a wider surface to guard (a second credential, a table of secrets) and a few accepted costs above. Bearer-authoritative and session-only stances keep that surface from reaching account management.

## Removing an example pack purges what it created; exports skip deleted rows (2026-10-23)

**Decision:** removing an example pack hard-deletes what the removal removes: the item and the connections that touch it, collections and their memberships, and cover attachments with the assets and stored files only they used. Stored files go only after the transaction commits. Anything the person edited, connected to their own content or still uses is kept exactly as before, and item types and presets stay soft-deleted (their rows keep slugs reusable and other rows may still name them). The purge use cases are `System`-only, pinned in the stance tests and reachable from no route. Personal exports and restores ignore soft-deleted items, connections and collections.

**Rationale:**

- The old removal only set `deleted_at`, and the export selected rows by owner alone, so every install and remove added another copy of the pack to every later export. Nothing ever hard-deleted content, so the rows also never left the database.
- A pack can be reinstalled from the catalogue, so a soft-deleted copy has no value.
- Skipping soft-deleted rows in the export fixes the symptom for everything deleted by hand too, and matches the vocabulary tables, which already ignored them.

**Consequences:**

- Removal is no longer recoverable. No undo was ever offered.
- **Behaviour change:** an item a person deleted by hand is no longer in their export. A future "Recently deleted" view (restore, and purge on request) will need its own export rule; until it exists, hand-deleted content stays soft-deleted and nothing purges it automatically.
- Rows left behind by earlier removals stay as they are: no clean-up command was built, because none is needed for this deployment.
- A purge removes every connection touching the item, whoever owns the other end, so callers must first confirm the item has none of anyone else's; pack removal keeps such items.
- `media_assets` has no `deleted_at`, so the export cannot filter it; an asset attached only to a soft-deleted item is exported as an orphan, which is harmless.
- Not built, by decision: a retention purge of hand-deleted content (`data purge-deleted`), superseded by the planned "Recently deleted" view.

## Collection, media, description and name conditions (2026-10-23)

**Decision:** four condition kinds join the search and smart-collection tree, additively (`v` stays 1): `collection` ("in" or "not in" a list of collections), `media` ("has" or "has no" media, optionally an image or a document), `description` (contains, is empty, is not empty) and `name` (contains, is). `description` and `name` are plain graph conditions, matched like free text (case- and accent-insensitive, `%` and `_` literal). `collection` and `media` need data that other modules own, so graph gets a small port of external predicates (`ExternalConditions`, with `CollectionDefinitions` to read stored smart definitions) that `entrypoints/api/shared/bridges/` implements over the collection and media tables; graph never imports either module. The collections page also offers **Save as new, linked to this collection**.

**Rulings:**

- **R25:** foreign data enters through the injected port, not as pre-resolved id lists and not by graph importing foreign tables. The SQL form is an `EXISTS` subquery (attachments by `target_id`, memberships by `item_id`); the in-memory evaluator has its own sibling implementation. Not chosen: an `id = ANY(array)` of foreign ids, because "has no media" would ship an array as large as the library. Cost: the bridge is a second place that knows SQL shapes.
- **R26:** a manual collection resolves by membership rows. A smart collection is inlined at query-preparation time from its stored definition (depth limit 3, a visited trail, at most 50 expansions per query) and is resolved under the owner's visibility, so a smart collection referenced by another is evaluated the same way as on its own page. Anything not visible to the caller (another person's, deleted or unknown) is stale: it matches nothing, carries a warning, and is indistinguishable from an id that never existed.
- **R27:** `media` counts attachments of the item itself, from any attribute key, whose asset is `attached` (staged and orphaned assets do not count, nor do thumbnails) and owned by the caller. `type: image` is a content type starting `image/`, `type: document` is any other. There is no soft-delete column on assets; orphaned is the deleted state.
- **R28:** "Save as new, linked" stores `in collection <this>` AND the ad-hoc conditions (filters, search text, type). Deleting the parent later makes that condition stale: the child matches nothing and shows a warning.

**Semantics as built:**

- The wire form keeps `mode` (`any` or `none` for `collection`, `has` or `none` for `media`). The internal collection port has no mode: it answers "any of these manual collections", and graph composes `none` as NOT over the live targets (manual predicates and inlined smart groups).
- An all-stale leaf matches nothing in both modes: `not in` a deleted collection is not "every item", consistent with stale field conditions. With a mix, stale ids contribute nothing and `none` negates the live ones.
- Like other leaves, `not in collection` and `media: none` are plain negations and match items of any type.
- Cycles: saving a definition whose collection list reaches the collection being saved, directly or through other smart collections, is a 400 naming the path (`a > b > self`). A cycle that does not involve the saved collection, a chain deeper than 3 or more than 50 expansions degrade to stale plus a warning, at save and at read, never recursion or a 500. A stored smart definition that no longer parses makes that target stale.
- The access scope is still applied last, and the predicates filter by owner too, so a condition cannot reveal another person's items, collections or media (tested through search, counts, `GET /node?collection=` and saving).
- The picker leaves the collection being edited out, so the page cannot offer a self reference; other loops are refused by the server and the message is shown in the dialog.

**Performance (100,000 items, one owner, Postgres 18, tables analysed, median of 5):** the new conditions cost 30 to 80 ms for a page plus the capped count; media has AND a 5,000-member manual collection is the slowest combination at about 240 ms (two semi joins make the planner scan `nodes`; below the 300 ms threshold, so left). `EXPLAIN` shows `ix_media_attachments_target_id`, `media_assets_pkey` and `collection_members_pkey` used per candidate row. No index or migration was added. An earlier run on un-analysed tables measured 820 ms and 1.6 s for the manual and combined cases; those were not reproducible after `ANALYZE`, and autovacuum analyses after a real import. A rewrite of `collection_predicate` that moved ownership out of the correlated subquery measured no gain and was not applied.

**Parameter ceiling removed:** `GET /node?collection=<manual>` used `id IN (ids)`, one bind per member (about 340 to 560 ms at 5,000 members, and asyncpg refuses more than 32,767 parameters). `NodeRepository.list` and `count` now bind one array (`id = ANY(:array)`): 158 ms at 5,000 members, 124 ms with a type filter, no cliff, same semantics.

**Known slow spot (undecided):** `GET /node?q=` counts exactly with no cap, so a very common term (15% of items) costs about 0.9 s, nearly all in the unaccent recheck of the trigram hits; a rarer term is instant. It is older than these conditions. The `SearchNodes` path is capped and takes about 100 ms. Options: cap it with `total_capped` like search, or drop the exact total for `q`. Not changed, because it is an API decision.

**Save as new, linked:** offered on smart collection pages (alongside "Save as new smart collection" and "Update this collection") and on manual pages when the search text or type is set (the only ad-hoc narrowing a manual page has), where it is the only save. The dialog says the new collection always holds the items of this one that match, so it follows it. It is blocked, with a reason, when the combined tree would exceed the depth or condition limits or the text is over 200 characters.

**Frontend:** the decoder drops unknown keys (only the server is strict) and requires canonical UUIDs for collection ids. While the collection list loads, chips read "a collection" and rows do not claim deletion; a failed read shows "Could not load your collections." with Retry. A removed collection reads "Deleted collection" in chips and "a collection that no longer exists" in summaries.

**Tests:** one scenario table (`test_node_search_external.py`) runs on both adapters; `tests/e2e/smart-collection-conditions.spec.ts` covers the builder, saving, stale references, both linked saves, the cycle message, isolation through a second user and the picker error state.

**Known limits:** a chain of nested smart collections deeper than 3 is a warning, not a refusal; the picker loads all collections (paged, at most 20 pages of 50).

## Connection conditions (2026-10-24)

**Decision:** a `connection` condition joins the search and smart-collection tree, additively (`v` stays 1): `{"kind": "connection", "mode": "exists" | "none" | "to", "relationship"?: slug, "direction"?: "out" | "in" | "any", "item"?: uuid, "where"?: group}`. `exists` needs at least one live connection, matching `relationship` and `direction`, whose far item is live, in the caller's scope and satisfies `where` if given. `none` is the negation of the same test. `to` is `exists` with the far item equal to `item`, and takes no `where`. `exists` and `none` take no `item`. The far-end `where` may not contain another connection condition, and its conditions count towards the 50-condition limit. Connections are internal to `graph`, so unlike `collection` and `media` they need no external-predicate port: the SQL adapter compiles them to correlated `EXISTS` over `edges`, and the in-memory evaluator reads the in-memory edge store.

**Rulings:**

- **S2 (shape):** as above. Soft-deleted connections and far items never count, and neither does a connection outside the caller's scope.
- **S3 (direction):** `out` means this item is the source and `in` that it is the target. For a relationship type declared non-directional the direction is ignored and either end matches. With no `relationship`, `out` and `in` apply to the stored source and target literally. `to` with a non-directional relationship also ignores direction. Cost: one more rule to explain in the builder.
- **S4 (stale):** an unknown or deleted `relationship`, or a `to` item that is deleted or not visible, makes the whole condition false with a warning carrying its path, in every mode, so `none` over a stale relationship matches nothing rather than everything. The warning text is the same for deleted, foreign and unknown items, so it does not reveal existence. A stale field inside a far-end `where` is stale only inside that filter (nested warning path, such as `where.children[1].where.children[0]`): the filter matches no far item, so `exists` is false and `none` is true, because there is nothing to exclude. Under `not` the result inverts as for any stale leaf.
- **S5 (in-memory parity):** `InMemoryNodeRepository` reads the same edge store that `InMemoryEdgeRepository` writes, wired once by `build_in_memory_graph_repos`; constructed without edges it behaves as before. One scenario table (47 scenarios, plus warnings, paging and a bare repository) runs against both adapters, the Postgres run being `integration`-marked.
- **Far-end collections (Sam's decision):** a far-end `where` may use a `collection` condition, including a smart collection that itself has connection conditions. That gives a second connection level through the back door, but it is bounded by the existing nesting limit (3) and expansion cap (50), both adapters agree (tested), and conditions inside an inlined collection do not count towards the caller's 50, because the limit applies to each parsed definition.
- **`to` and the far item:** `to` is checked at resolution (the item must be visible) and does not join the far node in SQL.

**Performance (Postgres 18, 100,000 items, 300,000 edges, one owner, about 30% of items without edges, best of 3):**

| condition                                  | first page (51) | count capped at 1,001 | exact count |
| ------------------------------------------ | --------------- | --------------------- | ----------- |
| exists                                     | 0.023 s         | 0.049 s               | 3.4 s       |
| exists, relationship, out                  | 0.020 s         | 0.198 s               | 0.39 s      |
| none                                       | 0.030 s         | 0.148 s               | 0.79 s      |
| none, relationship                         | 0.030 s         | 0.145 s               | 0.67 s      |
| exists, far-end tag (14% of items)         | 0.56 s          | 0.70 s                | 2.3 s       |
| exists, far-end type                       | 0.60 s          | 0.61 s                | 2.3 s       |
| exists, far-end name = (selective, 8 hits) | 1.6 s           | 4.2 s                 | 4.3 s       |

`EXPLAIN` shows `ix_edges_source_id` and `ix_edges_target_id` used as nested loops for `exists`, and index-driven merge anti joins for the first page of `none`; no scan per item. A far-end filter that is not selective becomes a hashed sub-plan. The slow case is a selective far-end filter (`name =` matching 8 items): the planner sometimes starts from the 300,000 edges instead of the filtered far set, costing about 1.6 s for a first page. Partial composite indexes on `(source_id, target_id)` and `(target_id, source_id)` where `deleted_at IS NULL` changed no timing, so no index or migration was added. Typical libraries are far smaller.

**Counting:** the exact, uncapped count for `exists` (3.4 s here) is slow, but the app never asks for it on the hot path: it uses the first page and the count capped at `TOTAL_CAP` (1,000), and fetches the exact figure in the background only for display. Revisit if an uncapped count is ever needed synchronously.

**Frontend:** the builder gains a Connection row (relationship, direction, an item picker for "Is connected to", and "Where the linked item..." as a nested group that cannot hold another connection). The picker searches on the server (`GET /node?q=`) rather than loading every item. Chips and summaries read "Has a linked item via Directed by", "Has no linked item" and "Connected to Casablanca"; user-visible text says connection, linked item and relationship, never node or edge. `shared/contracts/query-shapes.json` carries 11 valid and 16 invalid connection cases for both parsers.

**Tests:** `test_query_connection_scenarios.py` (both adapters), `test_query_connection.py`, `test_query_resolution_connection.py`, `frontend/tests/query-connections.test.ts`, and `tests/e2e/smart-collections-connections.spec.ts` (building and saving "films with no viewing", connected to an item, a far-end type filter, a deleted relationship type, and isolation through a second user).

**Update (2026-11-15):** a `connection` condition takes an optional integer `depth` from 1 to 25 (default 1), following the relationship through that many hops, so "inside this box at any depth" is one condition. It needs a `relationship` with a `direction` of `out` or `in`: `any`, no relationship or a non-directional relationship is refused at parse or resolution (a stale relationship stays false, as in S4). `to` with `depth` finds items that reach the target within that many hops; `exists` and `none` with a far-end `where` test every item reached within the depth. Postgres uses the recursive walk from "Following a relationship through several hops" (one uncorrelated walk for `to`, one correlated per row for `exists` and `none`); the in-memory evaluator uses `NodeRepository.reach`. Depth 1 keeps its original single-join path. Cases are in `shared/contracts/query-shapes.json`.

## Smart collections in example packs (2026-10-24)

**Decision:** pack format version 6 lets a collection carry a `definition` (a smart-collection query tree) instead of `items`. Giving both, or neither, is a parse error, as is `definition` in a file below version 6. Installing creates a `kind=dynamic` collection with the definition as given, in the same step as manual collections, after item types, relationship types and items exist so validation sees them.

**Rulings:**

- **S6 (portable definitions):** a pack definition may name only things a pack can name stably: item type slugs, relationship slugs, field keys, and the tag, text, type, date, favourite, name, description, media and connection `exists` / `none` conditions. The parser rejects a `collection` condition and a connection `item` (they are ids), with the path in the message. It does so by walking the JSON generically, because `examples` cannot import `graph`. Everything else is checked at install by the same definition checker `POST /collection` uses (`GraphDefinitionChecker`, over the search repositories), which replaced `RejectingDefinitionChecker`. A definition it refuses fails the step and rolls the whole install back. A definition that is only stale (a field or relationship the pack does not define) is accepted with a warning, as everywhere else, so a content test asserts every shipped definition has no warnings and the expected matches. Cost: no pack smart collection can refer to another collection or one specific item.
- **S7 (installed packs do not change):** nothing migrates an existing install. People who installed a pack earlier keep their hand-built lists until they remove and reinstall it. Cost: the shipped example and an old install differ.
- **S8 (what converted):** only where the pack's own data holds an honest rule. _Still to try_ (games) became "a board game with a condition recorded and no _Played at_ connection", which matches the old hand-built list exactly (the wishlist games have no condition). _Running low_ (parts) became "stock at or under the part's own reorder level" (`in_stock <= {"ref": "reorder_at"}`, type `parts-part`). Field-to-field comparison was already available as a `ref` operand (same type, one comparable kind), so no new condition was needed; an earlier note that it did not exist was wrong. It is not identical to the old list: it matches LM317, the 10-turn trimmer and the solder wire reel (1 in stock, reorder at 1), and no longer lists the 470 uF capacitor (12 in stock, reorder at 10), which was only ever there by hand ("close to the line"); no operator reproduces the old list, and the data was left alone. The Parts pack is at version 6. _Games for two_ stays manual: it is a judgement ("good with just the pair of us"), and a player-count rule would match nearly every game. One collection was added: _No poster yet_ (movies), films with no _For_ connection pointing at them from a poster. Games, Movies and Parts packs are at version 6; other packs and all pack ids are unchanged.

**Consequences:** a smart collection counts as an entity of kind `collection` in the installation, with a content hash over its name, description, empty member list and definition, so changing the definition counts as an edit and the collection is kept on removal, as a rename is. A smart collection has no members, so none of the "kept because a surviving collection holds it" logic applies to it. Because a rule runs over everything the person owns, _Still to try_ also picks up an installed add-on's games that have a condition and no game night. Installing twice is refused as before, and a clashing type slug still stops the install before anything is created.

## Personal exports can be listed and deleted (2026-10-24)

**Decision:** `GET /me/exports` lists the caller's unexpired personal exports (`id`, `size`, `created_at`, `expires_at`), newest first, and `DELETE /me/export/{backup_id}` removes one (204). Both use the existing `backup:own_data:export` permission, `Content` stance and cookie route class of the other personal export routes, so they are no more reachable by tokens than export itself. Another account's export, an unknown id and an expired export are all the same 404.

**Retention:** exports expire 24 hours after creation (`user_export_ttl_hours`, already a setting). Each account has its own store, so listing and deleting see only its own archives.

**Cleanup:** no new mechanism. Creating, downloading, listing and deleting an export all prune that account's expired archives first, and `backup prune` already removes expired exports across every account (`cleanup_user_exports`). An expired export is therefore never shown or served, even if nothing has pruned it yet. No scheduler was added.

**Also:** unknown paths and wrong methods under `/api` now answer with the usual problem+json body (`NotFoundError`, `MethodNotAllowedError`; `Allow` is kept). Paths outside `/api` and the SPA fallback are unchanged, and these default responses are not added to every operation in OpenAPI.

## OpenAPI links (2026-10-24)

**Decision:** success responses that return an id carry OpenAPI `links` to the operations that take it, so a client or Swagger can follow an id from one call into the next.

**Generated:** `entrypoints/api/openapi_links.py` runs in `configure_openapi()`. For a collection path (`/node`) and its item paths (`/node/{node_id}`, `/media/{asset_id}/promote`), every 2xx JSON response of an operation on the collection (create, list) or on the item itself (get, update) whose body has an `id` links to the other operations under the item path, mapping the path parameter to `$response.body#/id` (a list uses `#/0/id`, the first item). Links are named after the target's `operationId` (`GetNode`, `DeleteNode`). It skips paths with more than one path parameter, item paths with no collection to take an id from, and lists on the item path (`GET /media/for-node/{node_id}` returns assets, not nodes). A link a route declares is never overwritten, and a target the route already links to is not linked twice. The personal API token routes fall out of the convention.

**Written on the routes:** the personal export routes, because the list lives at `/me/exports` while the item routes are under `/me/export`. `POST /me/export` and `GET /me/exports` link to `DownloadExport` and `DeleteExport`.

**Swagger plugin:** `static/swagger-init.js` wraps Swagger UI's `operationLink` component (via `wrapComponents`) and adds an "Open `<operationId>`" button. Clicking it shows the target's tag and operation, turns on Try it out, fills the path parameters from the last response of the operation that offered the link (if that response has the link's status code), and scrolls to it. No dependency was added. Swagger UI is pinned at `swagger-ui-dist@5.33.0` (published 2026-09-16) with Subresource Integrity, as before; the plugin relies on the `operationLink` component name and the `layoutActions.show` / `specActions.changeParam` actions of that version, so check them when bumping it.

**Limits:** only `$response.body#/json/pointer` expressions are evaluated, by the plugin and by the generator; the other runtime expressions are neither generated nor followed. A link that cannot be evaluated still opens its target, with the field empty. Only the first list item is offered. Links are documentation: nothing enforces that the id is accepted by the target.

## Text search counts are capped (2026-10-24)

**Decision:** `GET /node?q=...` counts at most 1,001 matches, as smart collections and `POST /node/search` already do. `Total-Count` is then at most 1000, and `Total-Count-Capped: true` is added when there were more; it is absent otherwise. This also covers `q` combined with `?collection=` for a smart collection. Lists without `q` keep an exact `Total-Count`. Both headers are documented on the operation and `Total-Count-Capped` is CORS-exposed.

**Why:** for a very common term at 100,000 items the exact count behind `Total-Count` took about 0.9 s on every page, and the first page only needs the rows. The repository `count` takes the same optional `limit` as `search_count` (a `LIMIT` inside the counted subquery).

**Exact count on demand:** `GET /node/count` takes the same filters as `GET /node` (one shared parameter model, no paging) and returns `{"count": n}` with no cap, under the same `Content(ITEM_READ)` stance and scope. It is the slow, cheap-to-skip read: a client shows the capped figure ("1,000+") first and swaps in the exact one when this returns. This supersedes the "flag header" follow-up in R22 for the `q` case only; `?collection=<smart>` without `q` is still exact.

**Header convention:** no capped header existed (the other capped counts are body fields: `total_capped`, `item_count_capped`), so `Total-Count-Capped` is new, named after `Total-Count`.

## Recently deleted: restore and purge (2026-10-25)

**Decision (backend, as built):** items and collections get `GET /node/deleted`, `POST /node/{id}/restore`, `DELETE /node/{id}/purge` and the same three under `/collection` (fixed paths registered before `/{id}`). Use cases: `ListDeletedNodes`, `RestoreNode`, `PurgeDeletedNode`, `ListDeletedCollections`, `RestoreCollection`, `PurgeDeletedCollection`. "Restore" here is bringing a deleted row back, not backup restore.

- **T1 scope:** items and collections only. Connections, item types, relationship types, presets and media assets are not in Recently deleted.
- **T2 restore an item:** clears `deleted_at` and nothing else (`SoftDeletable.restore`). Connections and memberships were never touched by the delete, so they reappear; a connection deleted on its own stays deleted. Deleting an item type clears `type` only on live items, so a deleted item keeps the slug of a type deleted later. Restore then answers 409 (`NodeTypeDeletedError`) naming the slug. No API brings a deleted type back (there is no type restore); the way out is to create an item type with the same slug, since deleted slugs are reusable.
- **T3 restore a collection:** the only uniqueness rule is the per-owner slug among live collections (partial unique index `uq_collections_slug_live`; names are not unique). A live collection holding the slug is a 409 naming it, checked in the use case and backed by the index (a race gives the same 409). No automatic renaming. Memberships and a smart definition are untouched. Restore takes the collection id only: a deleted collection's slug does not resolve.
- **T4 purge:** hard-deletes one row already in the caller's Recently deleted list; a live row, an unknown id and another account's row are all 404. New permissions `graph:item:purge` and `collections:collection:purge` are held by members and administrators but are not token-grantable (subtracted in `TOKEN_GRANTABLE_PERMISSIONS`, so a token actor is refused with 403 even with every grantable grant); each implies nothing. An item's purge goes through the new `ItemDependents` port (bridge `item_dependents.py`), which reuses the `System`-only `PurgeAttachment` (asset and stored file only if no other attachment uses it; file removed after that commit) and `PurgeItemMemberships`; then the use case removes the item's connections (live or deleted) and the item. Dependents go first so an interrupted purge leaves the item in Recently deleted to be purged again; the steps are separate transactions, as for pack removal. A collection purge removes its memberships and the row. The existing `System` purge use cases and who may call them are unchanged.
- **T5:** restore uses the delete permission (`graph:item:write`, `collections:collection:write`).
- **T6 listing:** newest deleted first (ties by id descending), `limit` 1 to 100, `after` is the id of the last row of the previous page (a row no longer in Recently deleted gives an empty page), `Link` and an exact `Total-Count`. Rows are `DeletedNodeResponse` (`id`, `name`, `type`, `deleted_at`) and `DeletedCollectionResponse` (`id`, `name`, `kind`, `deleted_at`). **Deviation:** no `q` in version 1, so there is no capped count; the page filters in the browser. Restore returns the normal item or collection response; purge is 204.
- **T7, T8:** no retention and no empty-all, as planned. Exports still ignore deleted rows.
- **Smart collections:** one that refers to a purged (or deleted) collection reads as empty with the "That collection no longer exists." warning, never an error; restoring the referred collection makes it evaluate again.

## Retention purge of deleted content (2026-10-25)

**Decision (backend, as built):** deleted items, connections and collections are hard-deleted once they have been deleted for longer than a retention period, by `menagerist data purge-deleted [--older-than-days N] [--dry-run]`, meant to be run from cron. It completes the "no retention" gap left in Recently deleted (T7).

- **Scope:** instance-wide, across all owners, because the CLI has no signed-in person. Rows with `deleted_at` before the cutoff only; live rows are never touched. Soft-deleted item types, relationship types and presets were left out at first and are purged too from 2026-11-05 (`PurgeExpiredTypes`, `PurgeExpiredPresets`, run after items and collections): a type stays while any item or connection, live or deleted, carries its slug unless a live type has taken that slug over, and a preset stays while a live type links to it.
- **Setting:** `MENAGERIST_RETENTION_DELETED_DAYS`, default 30, minimum 1 (`RetentionSettings`, in `INSTANCE_SETTINGS`). `--older-than-days N` overrides it for one run; below 1 is refused with exit code 1.
- **Use cases:** `PurgeExpiredNodes` (graph) and `PurgeExpiredCollections` (collections), `System` stance, pinned in the stance tests. Commands carry an aware `older_than` and `dry_run` (and a `batch_size`, default 100); results return counts. The new `list_deleted_before(cutoff, limit)` and `count_deleted_before(cutoff)` reads on the node, connection and collection repositories are unscoped and ordered oldest first (ties by id); the content-scope architecture test lists them as exemptions. Work runs in bounded batches until nothing is left, each row in its own transaction.
- **Same path as a person's purge:** an item goes through `ItemDependents` (memberships, attachments, then assets and stored files only they used, files removed after their commit), then its connections (live or deleted), then the row. A row restored between listing and purging is re-checked and skipped. Collections remove their memberships with the row; items stay.
- **Connections:** those deleted on their own and old enough go first and are the ones counted; connections that go with a purged item are not counted separately, so a dry run gives the same numbers as the real run.
- **Composition:** `PurgeDeletedContent` in `entrypoints/api/shared/purge_deleted.py` (shared by the CLI and the scheduler) runs the graph purge then the collections purge and sums the counts; the modules import nothing from each other.
- **Dry run** changes nothing and prints "Dry run: nothing was deleted". A second run is a no-op. The command prints the cutoff (UTC) and the counts for items, connections and collections.
- **Media assets** have no `deleted_at`, so there is nothing to purge by age beyond what an item purge already removes (an asset and its file go only when no other attachment uses it). Orphaned and staged media keep their own TTL via `media cleanup`.
- **Scheduler:** the `data.purge_deleted` job (`entrypoints/api/shared/data_jobs.py`) calls the same composition with the same retention cutoff. It runs only when `MENAGERIST_RETENTION_PURGE_SCHEDULE` is set (empty by default) and cannot be started by hand from the Scheduled tasks page, because a permanent deletion should not be one click.

## Expired credentials and unused media are purged by scheduled jobs (2026-10-28)

**Decision:** three jobs contributed by their own modules (`modules/<name>/adapters/scheduling/jobs.py`) run in the worker, alongside the existing backup and run-history jobs: `identity.purge_expired` (sessions and API tokens, `MENAGERIST_IDENTITY_PURGE_EXPIRED_SCHEDULE`, default `15 4 * * *`) and `media.cleanup` (`CleanupExpiredMedia`, `MENAGERIST_MEDIA_CLEANUP_SCHEDULE`, default `30 * * * *`). An empty schedule turns a job off. The in-line sweeps are removed: `SignIn` no longer deletes expired sessions and `CreateApiToken` no longer deletes expired tokens.

**Rationale:** sign-in is the hottest, most security-sensitive write path, and an unbounded `DELETE` inside its transaction was housekeeping riding on a user action. Neither sweep was needed for correctness: an expired or idle session is rejected, and deleted, when it is presented, and the token limit counts only unexpired tokens (`count_active(now=...)`). The cost is that a deployment with no worker leaves expired rows in place until one runs, which is harmless and already visible through the worker readiness check.

Two more jobs finish the picture. `media.remove_stray_files` (`RemoveStrayMediaFiles`, `MENAGERIST_MEDIA_STRAY_FILES_SCHEDULE`, default `45 3 * * 0`) deletes stored files whose asset row no longer exists, which is what a failed file delete after a committed row delete, or a crashed upload, leaves behind; it only considers files older than the staged-upload window, because an upload writes its file before its row exists. `media.cleanup` now removes rows in batches of 100 per transaction and deletes the files after each commit (`on_commit`), so a failure leaves a stray file rather than a row pointing at nothing.

**Alternatives rejected:** keeping the sweeps as a fallback (two code paths doing the same deletion, one of them on the sign-in path).

**Jobs describe themselves.** `JobDefinition` carries a plain-language `title` and `description`, returned by `GET /api/v1/scheduling/jobs` and shown on Administration > Scheduled tasks; a catalogue test fails a job without them. A schedule key is the key of the setting that holds it, so whether an administrator can change it at runtime is read from the settings catalogue (`Tunable()`), not listed beside the job.

## Update checks (2026-10-29)

**Decision:** an administrator is told when a newer release exists, on the Status page. `CheckForUpdates` (system module) is the only place a release is discovered: the Check now button (`POST /api/v1/system/version/check`, 204) and the `system.update_check` job both call it. `GET /api/v1/system/version/detail` gains a `release` object read from the stored result; it never contacts GitHub. The design started from `menagerist-release-checking-hld`; the departures are below.

- **Source:** GitHub Releases for the repository in the build's `repository_url` (`BuildInfo`, written at build time). Only `https://github.com/<owner>/<name>` is accepted; the API URL is built from the validated parts, a redirect off `api.github.com` is refused, no token is sent, the body is capped at 2 MiB and one page of 30 releases is read. A build with no such URL has no `release` object and nothing to check. The link shown is rebuilt from the tag, never taken from the response.
- **Provider returns candidates, the domain chooses.** `ReleaseProvider.releases()` lists non-draft releases; `select_latest` picks the highest version the channel allows. Channel and ordering rules are therefore domain code at 100% coverage whatever the source, and "latest" is a version, not the newest publication (a backport can be published last).
- **Channels:** `stable` (no prereleases) and `preview` (everything, highest version wins, so a final after its candidate is found). `bleeding` is not offered. The channel is `release.channel`, a tunable choice setting (`MENAGERIST_RELEASE_CHANNEL`), so an administrator changes it on Administration > Settings; the settings form renders any string `enum` through the existing choice field and `coerce` refuses a value outside it.
- **Versions:** parsed by a small PEP 440 reading in `domain/version.py` (CalVer plus `a`/`b`/`rc`, `.post`, `.dev`), checked against `packaging` in a test. `packaging` is not a runtime dependency because the domain may import only standard-library primitives (pinned in `test_architecture.py`). A tag that is not a version is skipped.
- **Status is derived on read** from the installed version and the stored result, so upgrading never leaves a stale "update available". Beyond the design's states there are `ahead` (newer than every release on the channel) and `development` (a `.dev` or uncommitted build: "older" says nothing about upgrading, so no update is claimed). A source with no eligible release is `no_release`, never "up to date"; never checked, or a first check that failed, is `unknown`.
- **Storage:** one Postgres row per repository and channel (`update_checks`, key `github:<owner>/<name>:<channel>`), upserted in one statement, so a channel or repository change never reuses another's answer and overlapping checks cannot collide. A failed attempt updates only the attempt time and a fixed failure code (`network`, `timeout`, `rate_limited`, `not_found`, `bad_response`); the last good release stays. No upstream text is stored or shown. The table is `TableRule.SKIP` in backups, because the next check rebuilds it.
- **Throttle:** a check within a minute of the last attempt answers from the stored result, so the button and the schedule cannot hammer GitHub. The request is made with no transaction open.
- **Schedule:** `release.check_schedule` (`MENAGERIST_RELEASE_CHECK_SCHEDULE`, default `20 5 * * *`, tunable, empty turns it off). The check is on by default and sends GitHub only what any request does (address, a `menagerist/<version>` user agent); set the schedule empty to stop it. Check now still works with the schedule off.
- **Permission:** `system:release:check`, admin-only (not a member permission, not token-grantable), because it makes the server call out. Reading uses `system:diagnostics:read`.
- **HTTP client:** `httpx2`, moved from the dev group to runtime dependencies.

**Prerequisite:** the project has no GitHub Releases yet (no tags), so until one is published a check finishes with `no_release`. A release workflow that publishes the GHCR image should also create the GitHub Release, tagged as the CalVer version.

**Not built:** notifications, a banner outside the Status page, conditional requests (ETag), paging past 30 releases. GHCR comparison was added later, below.

## Telling a development build whether it is the current edge (2026-11-12)

**Decision:** a development build is told whether it is the published `edge` image, because "this is a development build, so it cannot be compared with releases" said nothing about whether the image was stale. The comparison is read from the registry, not baked into the build, and sits inside the existing check: the same schedule, the same stored result, the same quiet failure. Release builds keep today's version comparison untouched.

- **Read from the registry, because the tag moves.** A tag such as `edge` is a moving pointer, so a value baked in at build time goes stale the next time edge is published; the `org.opencontainers.image.revision` label does not. `PublishedImageProvider.revision()` (port, with an in-memory double) is implemented by `GhcrPublishedImageProvider` over the shared `OutboundHttp`, so the address rules, User-Agent, timeouts and size cap are the ones every outbound request gets. Four anonymous reads, because that is how a registry stores the answer: a pull token, the image index, the manifest for the running platform, then the config blob holding the label.
- **The running platform, not a fixed one.** The architecture comes from `platform.machine()`, mapped to the names an image index uses. An attestation entry (`architecture: unknown`) is skipped; an architecture the image does not publish falls back to any listed manifest, since the revision is the same whichever platform built it.
- **A yes or no, not a count.** `EdgeComparison` reports `current`, `behind` or `unknown` with both shortened revisions and a GitHub compare link when they differ. No "3 builds behind": a registry cannot say how many builds apart two tags are, GitHub's `ahead_by` counts commits rather than images, and for a rebased or forked build any count is meaningless. The commit list is one click away instead.
- **Uncommitted is `unknown`, not `current`.** A dirty build at edge's commit is not the published image, so comparing its revision would answer a question nobody asked. `is_development` is the one definition of "development build" (a `.dev` version or a dirty tree), used both by `assess` and to decide whether to read the registry at all, so the check never fetches something the Status page would not show.
- **Edge failure never fails the release check.** The registry read is wrapped separately: an unreadable registry logs and leaves `edge_revision` unset, while the release half of the check still records its success. The revision is stored beside the release (`update_checks.edge_revision`, nullable) because one check discovers both, and a failed attempt keeps the last revision read, as it already does for the release.
- **A deployment switch for calling out at all.** `release.check_enabled` (`MENAGERIST_RELEASE_CHECK_ENABLED`, default on) is deliberately **not** `Tunable()`: it is set by the environment or Compose, so an administrator cannot turn it back on from the interface. Off means nothing contacts `github.com` or `ghcr.io` — `system_job_contribution()` registers no job at all (so no cron is evaluated and Scheduled tasks offers no row to run by hand, unlike an empty schedule, which still shows a runnable "Not scheduled" row), and `CheckForUpdates` raises `UpdateChecksDisabledError` (409), so a stale client or a direct API call cannot call out either. One guard covers both hosts because the registry read sits inside the same use case. `GET /system/version/detail` reports `update_checks_enabled` and the Status page hides Check now and says the deployment turned checks off; `release.check_schedule` and `release.channel` stay in the settings with nothing behind them.
- **Naming:** the API schema is `EdgeBuildResponse`, not `EdgeResponse`, because the graph module already publishes an `EdgeResponse` (a link between two items) and the generated client would otherwise qualify both names. "Edge" meaning a published image appears only in this administrator-facing card.

**Not built:** a build count or commit count, an edge release channel (the Status page detects a development build itself rather than asking an administrator to declare one, and `ReleaseChannel` orders published releases, which a single moving tag has none of), digest comparison instead of the revision label, and reading any registry other than GHCR.

## Changing and clearing an item's type (2026-10-29)

**Decision:** an item's type can be changed or removed after it is set. In `PATCH /api/v1/nodes/{id}`, `type` set to a slug sets or changes it, `null` removes it, and leaving it out keeps it; a blank string is an error. The attribute values are never touched by a type change.

- **Null means clear, absent means keep.** The request tells them apart with `model_fields_set` and passes `clear_type` on the command; `Node.clear_type()` is a separate domain method, so `Node.update(type=None)` still means unchanged and a blank string is still refused. (The type `icon` and `colour` clear with an empty string; they predate this and could move to `null` the same way.)
- **Values are kept.** Deleting an item type already clears it from items and keeps their values, so an item with values no schema describes is an existing, supported state, and the attribute editor already shows them as free-form rows. Retyping reuses that rather than converting or deleting anything.
- **The client decides whether to ask.** `retypeImpact` (frontend) lists values with no field in the new type or the item's own fields; only then is there a confirmation. A name that is both an item field and a field of the new type cannot be merged (`merge_attribute_schemas` rejects it), so that change is refused with an explanation.
- **A new type name still creates the type** on the way through, as setting a first type does.

**Alternatives rejected:** refusing a change when values would not fit (strands people on a wrong type); deleting or converting values (loses data); an empty string to clear (an easy accident, and `null` is the standard JSON Merge Patch way).

## Item type icon and colour, and a random item (2026-10-29)

**Decision:** an item type has an optional `icon` and `colour`. The server checks only their shape: `colour` must be one of nine palette names (the list is `shared/contracts/type-colours.json`, read by a backend and a frontend test), and `icon` must look like a Lucide name (lower-case words joined by dashes, at most 64 characters). It does not know which icons exist. `GET /api/v1/nodes/random` takes the list's `type`, `favourite` and `collection` filters and returns one matching item, or 404.

- **Icon names live only in the frontend.** Which icons can be drawn is a bundle-size decision (`frontend/src/lib/type-icons.ts` imports a curated set), so a shared list the server enforced would add a second source of truth and make a frontend upgrade a backend change. A frontend test checks every name exists in the installed `@lucide/svelte`, and a name the frontend cannot draw shows the generic icon.
- **Palette names, not hex values,** so dark mode and contrast stay a frontend decision.
- **Update semantics.** An omitted field is unchanged and `null` removes it (a blank string is an error, as for an item's type), so a client can tell "leave it" from "remove it".
- **Random is a repository method,** not a client-side pick: the list pages by cursor and cannot jump to the n-th item. `ORDER BY random() LIMIT 1` reads every match, which is fine for a personal collection and keeps the choice uniform. `q` is ignored: a random pick from a text search is not wanted.

**Alternatives rejected:** an icon list shared with and enforced by the backend (above); free hex colours; picking client-side after fetching a page (biased and heavy).

## Counting many searches and items per type (2026-10-29)

**Decision:** the Home dashboard's numbers come from two read-only endpoints, not from loading items. `POST /api/v1/nodes/search/counts` takes up to 20 named condition trees and returns `{counts: {name: {total, total_capped, warnings}}}`; `GET /api/v1/nodes/count/types` returns `[{type, count}]` for the item types the caller has items in, with `type: null` for untyped items. Both are `Content(ITEM_READ)` and scoped to the caller like every other content read.

- **Same query language, same resolver.** `SearchNodeCounts` runs each tree through `prepare_query` and `NodeRepository.search_count`, the path `POST /node/search` uses, so a count can never disagree with the list a search for that query returns, and a saved dashboard filter links to the Items page with the same `?f=` token. Sort keys are validated but ignored.
- **Exact, with a ceiling.** `GET /node/count` is exact but only knows the simple filters, and `POST /node/search` counts to 1,000 (`TOTAL_CAP`). These counts are exact up to `COUNT_CAP` (100,000); past it `total_capped` is true. The repository stops counting one past the cap so "exactly the cap" is told from "more".
- **Per-type counts are grouped in the database.** `NodeRepository.count_by_type` is one `GROUP BY type` (ordered by count descending, then slug with `C` collation, NULL last), with an in-memory twin; both run the same scenarios. Only types with at least one of the caller's items appear, so the shared type catalogue cannot inflate numbers, and there is no per-type request loop or type cap.
- **Errors name the query.** A malformed tree is a 400 whose `detail` starts `queries.<name>:` (and a bad batch `queries:`), so a client knows which count failed. Names are 1 to 64 letters, digits, dots, dashes or underscores.
- **Shapes follow the neighbours.** One structure per endpoint: an object keyed by name (like search's wrapper object), and a bare array of rows (like `GET /node/item-fields`). No hyphens in the paths.

**Alternatives rejected:** a dedicated `GET /node/stats` with hard-coded definitions (the definitions would drift from the Items filters); `?group=type` on `GET /node/count` (one URL, two response shapes); looping `GET /node/count?type=` per type (many requests, and a cap on how many types are looked at); uncapped counting with no ceiling (an unbounded scan on a very large library).

---

## Flatten the development migrations before the first release (2026-11-01)

**Decision:** the 37 migrations written while the schema was taking shape became two: `cd0c974e3e33_initial_schema` (every table, index, the `immutable_unaccent` function and the `pg_trgm` and `unaccent` extensions) and `e6f7a8b9c0d1_seed_builtin_choice_lists` (the built-in presets, unchanged apart from its parent). From the first release, a revision is never edited or removed: schema changes are new revisions on top.

**Rationale:** nothing had been released, so no deployment had a database at an old revision, and the history carried renames, dropped seeds and index swaps that a new installation would replay for no benefit. Doing it before `main` has a history costs nothing; afterwards it needs a migration path for every installed database.

**Where the old chain is:** the original 37 migrations are in the `archive/initial-implementation` tag, which keeps the whole development history reachable after the branch was squash-merged into `main`.

**Checked by:** migrating an empty Postgres with the old chain and with the new one and diffing `pg_dump` output: the schema (tables, column order, defaults, indexes, constraints, functions, extensions) and the seeded rows were identical, apart from timestamps. The migration tests (`test_upgrade`, `test_up_down_consistency`, `test_model_definitions_match_ddl`) pass.

**Consequence:** a development database created before this change records a revision that no longer exists, so `alembic upgrade` refuses to run. Its schema is identical, so either recreate it (`poe db-down`, then `poe db-up`) or adopt the new history with `alembic stamp --purge e6f7a8b9c0d1` from `backend/`.

---

## Migrations take a Postgres advisory lock (2026-11-03)

**Decision:** `upgrade_with_backup` holds `pg_advisory_lock` on `AdvisoryLock.MIGRATION` for the pre-migration backup and the Alembic upgrade, so `serve --migrate` is safe with several instances. This supersedes the "single-instance deployments" caveat in the one-image entry above.

**Rationale:** the lock must be session-level on its own autocommit connection, because Alembic opens its own connection in `env.py` and the backup runs in separate transactions; Postgres drops it if the process dies. The "is anything pending?" check runs only once the lock is held, so an instance that waited sees a migrated database and takes no second backup. The upgrade runs in a thread because `env.py` starts its own event loop. Restore (CLI and the first-run API route) also takes the migration lock, so the two exclude each other; a migration takes no other lock, so there is no ordering to deadlock on.

**Lock keys:** every advisory lock is an `AdvisoryLock` member, with a key derived from the first 8 bytes of `blake2b("menagerist:<name>")` as a signed 64-bit integer. The old hand-numbered keys were dropped; locks last a transaction or a migration run, so the only constraint is not running old and new versions against one database mid-upgrade.

**Not done:** `create_backup` does not take `BACKUP_RESTORE`; a restore is already excluded from the pre-migration backup by the migration lock.

---

## Every environment variable has one documented home (2026-11-04)

**Decision:** the generated `.env.example` and `docs/settings.md` also list the variables Docker Compose substitutes (`MENAGERIST_IMAGE` and the `POSTGRES_*` tuning values), read from the `${NAME:-default}` references in the Compose files with a description kept in `platform/config/_compose.py`. Generating fails if a referenced variable has no description or a description has no reference. The header notes the two values the image bakes in (`MENAGERIST_API_FRONTEND_DIST_PATH`, `MENAGERIST_SERVER_IN_CONTAINER`), and a test checks the Dockerfile still sets them. `docs/DEPLOYING.md` links to the section instead of repeating the defaults.

**Decision:** application code reads the environment only through a settings class. `MENAGERIST_SHARED_DIR` became `SharedDataSettings.shared_dir`, marked `Internal()` so the reference skips it (the class stays in `ALL_SETTINGS`); it is loaded fresh, not cached, because it is read rarely and by a migration that has no database. An architecture test fails on `os.environ` or `os.getenv` outside `platform/config`.

**Standard names:** `TERM`, `NO_COLOR` and `KUBERNETES_SERVICE_HOST` are owned by the terminal, no-color.org and Kubernetes, so their fields carry a `validation_alias` of the exact name, as `TZ` does (`TerminalSettings`, `ServerSettings`). `TERM` and `KUBERNETES_SERVICE_HOST` are marked `Internal()` and left out of the operator reference; `NO_COLOR` is documented. `TerminalSettings` is read fresh rather than cached, so colour detection works before the application is configured. **Alternative rejected:** allow-listing four files to read them from `os.environ`; it left an exception in the architecture test.

---

## Favourites belong to a person (2026-11-04)

**Decision:** a favourite is a row in `node_favourites` (`user_id`, `node_id`, `created_at`; the pair is the primary key), not a column on the item. Starring an item changes only the caller's row, so once items can be shared everyone keeps their own stars. The migration copies each existing flag to the item's owner and drops `nodes.favourite`; its downgrade puts the flag back from the owner's row.

**Reads:** `Node.favourite` stays on the entity as what a read reports for the viewer, filled in by the repository from the scope's person (`False` under `everyone()`, which names nobody). It is never written by `save`. The `favourite` filter on `GET /node` and the `favourite` search condition become an `EXISTS` on the table for the same person, so a saved search judges favourites for whoever runs it. The SQL repository marks results with one extra query per page; the in-memory twin marks the stored node in place just before each read returns.

**Writes:** `NodeRepository.set_favourite(node_id, favourite, *, scope)` favourites or unfavourites for the scope's person (a node outside the scope does nothing; `everyone()` raises `ValueError`). A favourite-only `PATCH /node/{id}` does not touch the item, so `updated_at` and everyone else's view are unchanged. Creating an item with `favourite: true` makes it its owner's favourite.

**Caching:** because a toggle no longer moves `updated_at`, the node ETag includes the viewer's favourite state. `GET /node/{id}` therefore ignores `If-Modified-Since` and answers 304 only for a matching `If-None-Match`, because a date cannot show the viewer's star is unchanged (unstarring leaves no timestamp). `Last-Modified` is still sent, and `If-Unmodified-Since` on `PATCH` still compares `updated_at`.

**Cascade:** `node_id` is a foreign key with `ON DELETE CASCADE`, so purging an item removes its favourites (the in-memory twin does the same). A soft-deleted item keeps its favourites, so a restore brings the star back. `user_id` has no foreign key, as `owner_id` has none, because accounts belong to another module; the app has no user deletion today, so nothing needs removing.

**Backup:** `node_favourites` is `KEEP` in instance backups. The user archive carries only the exporting person's rows for their live items (last in the table order) and sets `user_id` to the importing account. An archive written before this migration is refused by the revision check like any other.

**Not changed:** example packs never set the flag (the music pack's "favourite" is a tag) and `_node_content` leaves it out on purpose, so installing, editing and removing packs is unaffected; a pack's smart collection with a `favourite` condition now shows the viewer's own favourites.

---

## A service worker for resilience, not offline data (2026-11-06)

**Decision:** the app registers a small service worker (`frontend/src/service-worker.ts`, SvelteKit's native support, no PWA library). It precaches the build's hashed files, the SPA shell (`/200.html`, which holds no account data) and one static offline page, answers those from Cache Storage and loads pages network-first. When the server cannot be reached it answers the page load with the cached shell, so the real app starts and shows its own offline screen (the sign-in check tolerates being offline and retries when the connection returns); `offline.html` is only the last resort for when the shell is not cached yet. It handles same-origin `GET` requests only and never `/api/*`, so no API response, sign-in, admin page or media is stored; the allowed set is a pure function (`lib/service-worker/policy.ts`) with unit tests, and an e2e test reads Cache Storage back.

**Updates:** each build has its own cache, and the new worker deletes earlier ones on activation. The worker never calls `skipWaiting()` on install. The root layout registers it by hand (`serviceWorker.register` is off) so a waiting version is offered in a toast and applied only when the person taps Reload, because the reload would lose unsaved form state. A tab that stays open checks for a new version when it is shown again. `?reset-app-cache` unregisters the worker and deletes its caches, and `SpaStaticFiles` serves `service-worker.js` with `Cache-Control: no-cache` so a fixed worker is picked up at the next check; a missing script is a plain 404, which makes browsers drop the worker.

**Alternatives rejected:** `@vite-pwa/sveltekit` (Workbox), whose precache manifest and generated worker are more machinery than a shell-only worker needs; caching pages or API responses for a read-only offline mode, which is the separate offline-data design.

---

## Duplicating an item (2026-11-07)

**Decision:** `POST /nodes/{node_id}/duplicate` (a verb sub-resource, like `/restore`) creates a new item from an existing one and returns it with `201`. The copy takes the original's type, description, attributes, tags and per-item fields, deep-copied so later edits to one never reach the other, and gets its own id and timestamps and the caller as owner. It is not a favourite and has no history of the original. The body has a required `name` and four flags: `copy_relationships`, `copy_media` (every attachment but the cover) and `copy_cover` default to off, `copy_collections` to on. The item page offers it as a Duplicate button that opens a dialog with the name ("Copy of …", selected) and the four choices; on success the app opens the copy.

**Media and collections are other modules.** `DuplicateNode` (graph) commits the copy and its connections in one transaction, then calls an `ItemCompanions` port, implemented by a bridge (`entrypoints/api/shared/bridges/item_companions.py`) over two use cases of their own: `CopyItemMedia` (media) and `CopyItemMemberships` (collections). Each runs in its own transaction with the caller's actor, so its own permission applies; a token therefore needs `graph:item:write` plus `media:item:write` and `collections:collection:write` to use every option (the composite is pinned in `test_token_grants.py`). A failure in a later step leaves the copy without that extra rather than undoing it.

**Choices that are not obvious:**

- Media is copied, not shared. Each copied attachment gets a new asset (`MediaAsset.duplicate`) and its own stored file and thumbnail (`MediaStoragePort.copy`), so the two items are fully independent. Sharing one asset was rejected: the gallery's Delete is `DeleteMedia`, a hard delete of the asset and its file with the attachment rows cascading, so deleting a photo on the copy would have deleted it from the original. Files are named by asset id, not by content hash, so storage has no deduplication to lean on; the cost is the extra disk space of each copy. Files are copied before the rows commit, and the copies are removed again if anything fails; a source file that is not in the attached bucket is skipped. One source asset used by two attachments (cover and gallery) is copied once.
- Cover and media are independent. The cover is the attachment with the `cover` key; it is copied by `copy_cover` and keeps that key, and `copy_media` copies the rest. Copying media alone gives a copy with no cover.
- Collections: only manual ones. A smart collection holds whatever matches its rules, so the copy joins it on its own if it fits. Deleted collections are skipped.
- Connections are repeated in the same direction (the copy takes the original's end). Only connections the caller can see are copied.
- Values are not re-validated against the type: they were valid on the original. A field that must be unique (a serial number, say) is copied as it is.

**Rationale:** the issue asked for a copy of the fields and tags with a choice about relationships and media, defaulting to neither. Collections default to on, and the cover is its own choice, at the owner's request: a copy is usually another entry in the same series, and a variant may want the same look without the whole gallery. Real copies cost disk space, but they keep deleting a photo on one item from affecting the other, which sharing could not do without changing how media deletion works.

## Types belong to a person (2026-11-09)

**Decision:** item types and relationship types are owned, like items. Each has an `owner_id`; a slug is unique per owner among live rows, not across the instance; and a person sees and edits only their own types. There are no system-seeded types: a fresh install has none, and an item with no type is fine. Types arrive by creating one or by installing an example pack, and belong to whoever did so. An item's type is still a slug, resolved inside the item's owner's types.

**Choices that are not obvious:**

- Not per collection. Scoping types to a collection would break reuse across collections (one Person type across Comics and Vinyl) and undercut relationships between items.
- Two people who install the same pack each get their own copy, so duplicate types across owners are expected. The old behaviour, where a second install reused the first person's shared types, is gone. Sharing a type is a later feature, handled by the same access policy as sharing items, not a visibility value on the type.
- Visibility is owner-only. Administrators get no special view of other people's types until sharing exists.
- Deleting a type and purging an attribute used to be administrator-only because they rewrite everyone's content. A type now only reaches its owner's content, so the owner may do both; the permission names are unchanged.
- Migrating shared types: a type used by items or example installations of several people becomes one copy per owner, so no one is left with a slug they cannot see. Unused types go to the earliest administrator, or stay ownerless until the first administrator claims existing data. The owner column becomes NOT NULL with the existing owner-columns follow-up.
- Media needs no ownership model. Files are named by asset id, not by content hash, and every asset row has its own owner, so there is no cross-owner sharing or reference counting to scope.
- Parent types and subtypes are out of scope (#320).

**Rationale:** sharing (Stage 2) depends on every piece of data having an owner, so types are settled first. Owner scoping matches items and keeps one access policy.

## "Settings" means one thing (2026-11-13)

**Decision:** the page routes are grouped by what they are, so `/settings` only holds actual settings. Anything a collector authors lives under `/library`: `/library/item-types`, `/library/connection-types`, `/library/saved-fields`, `/library/examples` and `/library/recently-deleted`. `/settings/account` is unchanged, and the instance configuration moves from `/admin/settings` to `/settings/server`. `/admin/users`, `/admin/devices`, `/admin/backups`, `/admin/scheduled-tasks` and `/status` keep their paths. The page and sidebar entry for relationship types are now called Connection types, to match the route and the vocabulary in design §24. API paths and `relationship` in the backend are unchanged.

**Choices that are not obvious:**

- A clean break, with no redirects. Menagerist is self-hosted and nothing outside the app links to these pages, so old bookmarks are the only cost, and a `reroute` hook would be a permanent table of dead paths. Old `?section=` links and `#setting-<key>` anchors move with the page.
- The route prefix is `/library` because that is already the sidebar group's name, so one shipping label is reused instead of a new concept being added. "Types & fields" was considered as a section name and not needed.
- Example packs and Recently deleted sit under `/library`, as they install, hold and restore library content, even though Examples is also a first-run affordance. The Settings hub still lists every entry as a tile.
- `/status` stays top-level: it is read-only server information open to everyone, so `/admin/status` would suggest a permission it does not need, and `/settings/status` would bring back the double meaning. `isManageRoute()` reads the registry, so no path is special-cased.

**Rationale:** the registry in `manage-nav.ts` already drives the sidebar, the hub tiles and the mobile tab bar, so the rename was an edit to its hrefs plus the route directories. The generated `RouteId` type makes a missed reference fail `poe typecheck-frontend`.

## A transfer module owns the targets (2026-11-13)

**Decision:** the ports that create, inspect and remove content (`PresetTarget`, `GraphTarget`, `CollectionTarget`), the bundle types they take (`PackPreset`, `PackItemType`, `PackItem` and the rest), `EntityKind` and `InvalidPackError` live in `modules/transfer/`. `examples` depends on `transfer` and never the reverse; `transfer` imports no other module. The adapters stay in `entrypoints/api/shared/bridges/` (`transfer_targets.py`), because they drive other modules' use cases and modules may only meet there. The cover target stays in `examples` with its bridge (`example_targets.py`).

**Choices that are not obvious:**

- Behaviour-preserving move (#231a): names, the `example_installations` table, the `/examples` API and the permissions are unchanged. The `pack` to `bundle` and `installation` to `run` renames, and the move of the ledger and removal logic, wait for #231b so this change is only moves and imports. _(Done in #231b, 2026-11-14: see below.)_
- The bundle types moved with the ports because the ports take them; leaving them in `examples` would have made `transfer` import `examples`. `EntityKind` moved for the same reason.
- Targets are neutral about who installs. A caller that does not record a run in the example ledger (the planned preset and starter-type catalogue, #100) installs without the "Example" marker, which comes only from that ledger.
- Whether the bundle format is public is still open (#230).

**Rationale:** the example-pack installer is the only code that writes a whole bundle today, and later importers (#230, #238) and the catalogue need the same targets. Moving them first keeps those changes from untangling example-specific code.

**The ledger follows (#231b, 2026-11-14).** The run ledger (`Run`, formerly `Installation`, with `EntityRecord`, `Outcome`, `REMOVAL_ORDER` and `adoptable_records`), its `RunRepository` port and adapters, the removal rule and `settle_run` / `settle_records` moved into `transfer`, and the bundle types became `BundlePreset`, `BundleItemType` and so on (`InvalidBundleError`, `InvalidRunStateError`).

- No migration: the `RunModel` keeps the `example_installations` table and its `pack_id` column, mapped to `Run.bundle_id`. Stored data, the `/examples` API and its "installation" wording are unchanged; an example pack's install is still an installation to the person.
- Removal takes a `RemovalTargets` (presets, graph, collections, plus `others` by kind). Covers stay in `examples` and are passed as `others`, so `transfer` never learns about them; the rule that a kept cover is not reported moved to `examples` (`reported_kept`).
- The two internal errors were renamed. Neither appears in `openapi.json`; `InvalidBundleError` is raised only for a malformed shipped pack.

**Plan, apply, settle (#232, 2026-11-14).** An install first builds a plan, then applies it, then settles the run. The plan type (`Plan`, `PlannedEntity`, `PlanAction`, `PlanBlocker`) is in `transfer`; the planner is `plan_bundle` in `transfer` (example packs call it through `plan_install` in `examples`, which gathers what they alone need), and the dry run is `GET /examples/{pack_id}/installation/plan` (`PlanExamplePackInstall`, the install permission).

- The plan holds every decision the install used to make on the way: what is taken back from an earlier removal, whether a kept connection still joins the same items, and which adopted items keep a cover of the person's own. Apply only follows it, so the dry run and the install cannot disagree.
- An entity conflict (a taken type name) and a blocker (already installed, a required set missing) both stop the install, which raises the same errors as before, in the same order. A blocker's `code` is the error class name, so it matches the problem `title`.
- An installed set's plan lists no entities: every type would clash with its own copy, which says nothing useful.
- The install plans again rather than taking a plan from the client, so nothing a client sends can widen what is applied. A plan can go stale between the dry run and the install; the install's own plan is the one that counts.
- `create`, `unchanged`, `conflict`, `skip` and `ambiguous` came first. `update` arrived with importing a source again (#234); "no longer in the source" has not yet.
- Applying still records each entity as it is made, so a failure part-way is undone as before.
- The catalogue plans the same way (#450), with `GET /catalogue/{entry_id}/installation/plan` (`PlanCatalogueEntryInstall`, `catalogue:entry:install`) as its dry run. A taken name is skipped, not a conflict, so a catalogue plan is always ready; it still has `ready` and `blockers` so one preview can show either plan. The list's "present" count is the plan's `unchanged` count. Since #454 it plans through the shared pipeline below.

**One import pipeline (#454, 2026-11-15).** Every import is decoded into a neutral `Bundle`, planned by one `plan_bundle` and applied by one `apply_bundle`, in `transfer`. Sources differ only in how they are decoded and in a policy, not in their own planners.

- A codec turns a file into a bundle and back (`BundleCodec`); a `CodecRegistry` maps format ids to codecs and is a plain mapping filled at the composition root, not the plugin system of #240. The first codec is the `menagerist-bundle` file, `{format, version: 2, presets: [...], relationship_types: [...], item_types: [...]}`. Version 1 (presets only) still imports; an export is always version 2. An item type's fields name the saved lists they use as `{"$preset": ref}`, with the list's id as the ref, and exporting a type includes the lists it uses so the file imports on its own. Import plans types with `ClashPolicy.SKIP`: a taken name is `unchanged`, and the markers resolve to whichever list the person ends up with. A taken name is skipped rather than offered as a copy: importing keeps what the person has, and a copy can be made by renaming the type first. The CSV import (#238) is meant to be the next codec.
- `menagerist-bundle` replaces `menagerist-presets`, which is no longer read. The product is in alpha with one user, so there is no compatibility path. The format is public: it is what people save and import again, and items and collections are to join it in later versions.
- An exported preset's `ref` is its id, so the same preset has the same ref in every file; chunked exports cannot clash, and later source links (#233) can key on it.
- `ClashPolicy` holds what differs between sources: a taken type name is `unchanged` under `SKIP` (the catalogue, files) and a `conflict` under `CONFLICT` (example packs). What only example packs need travels in `BundleExtras` (`transfer/application/extras.py`): the ledger that records each entity as it is made, what an earlier removal kept and is taken back, the required packs' entities, blockers, the collection target and generated covers. Its defaults add nothing, so files and the catalogue never see them. `requires` and `links` stay in `examples`, which resolves the first before planning and applies the second after settling.
- Planning calls `PresetTarget.check` first, so the dry run refuses a file just as importing would. A repeat of an earlier preset in the same bundle is `unchanged`, as importing makes it once.
- The routes are `POST /bundles/import/plan`, `POST /bundles/import` and `POST /bundles/export` (the ids in the body; the first version was a `GET` with `preset_ids=`). They need `transfer:bundle:import` and `transfer:bundle:read` (export is reading, so read-only tokens can export); the targets still check the presets and types permissions underneath. The old `/presets/import` and `/presets/export` are gone.
- A bundle's connection may carry `again: true`, written only where true. Export marks the second and later connections of the same two items and type, so importing makes each one instead of skipping the repeats; a file without the key reads as before.
- "The same preset" is one formula, `preset_key` in `transfer`, which the presets module now uses rather than its own copy. Preset hashes are worked out each time, not stored, so moving it needed no migration.

## Presets belong to a person (2026-11-13)

**Decision:** presets (choice lists, saved fields and field groups) are owned, like item and relationship types. Each has an `owner_id`, and a person sees and edits only their own. The built-in presets and the `builtin` flag are gone. The seed revision `e6f7a8b9c0d1` is left as it is, because revisions are immutable, and a new revision, `b8e2d4f6a1c3_owned_presets`, undoes its effect: it deletes every built-in that nothing references, and copies a referenced built-in once for each person who uses it, repointing that person's links. A fresh install therefore has no presets. Unreferenced user-made presets go to the earliest administrator, or stay ownerless until the first administrator claims existing data (`ClaimOrphanedPresets`). Choice-list links resolve only inside the acting person's own presets, and example packs installed by two people give each their own lists.

Links are repointed wherever they live: item types, items' `extra_schema`, other presets' definitions (including a field's `x-menagerist.origin.preset`) and the preset ids recorded by example installations. Installation records for types and items whose stored content hash still matched keep matching after the rewrite, so a later uninstall does not read them as edited.

**Choices that are not obvious:**

- A referenced built-in is copied per user, not kept as a shared row. Nobody could edit a built-in, so copies lose nothing, and deleting one person's copy cannot affect another's types or items. This follows the migration for types (`f1a2b3c4d5e6_owned_types.py`).
- An unreferenced built-in is deleted rather than given to anyone. Nobody could edit it and it can be installed again from the catalogue.
- Per-user export includes all of a person's presets, not only the ones in use. Import never links to another person's preset. It keeps ids, so importing into a second account while the donor's rows still exist is refused, as for types.
- The owner column stays nullable, as for types, so ownerless rows are claimed by the first administrator.
- Sharing presets, or an administrator publishing them to everyone, is a later option. Nothing here blocks it.
- This must ship in the same release as the planned catalogue (#100). On its own it leaves nobody with the old built-ins.

**Rationale:** the ownership model for types ("Types belong to a person" above) applies to presets too, so every piece of collector content has one owner and one access policy. The install side of example packs and the planned catalogue use the neutral targets described in [A transfer module owns the targets](#a-transfer-module-owns-the-targets-2026-11-13). A clean install with nothing preinstalled is the intent, and people install what they want.

## A catalogue to install presets and starter types from (2026-11-14)

**Decision:** the former built-in presets ship as a `catalogue` module of JSON entries instead of database rows. An entry is a named group: a saved list (Condition grades, Countries), a saved field, a saved field group, or the starter types (Person, Place, Organisation, Event, Book, Note and four relationship types). A person installs an entry from "Install from catalogue", in the preset picker and on the Saved fields page, and gets ordinary presets or types that they own, edit and delete. Nothing is installed unasked, so a fresh install has no presets or types.

**Choices that are not obvious:**

- The catalogue installs through the `transfer` targets, as the signed-in person: the preset target runs the presets module's import, and the graph target creates types by slug. It has no persistence, ports of its own beyond the entry catalogue, or ledger, and it never touches `examples`. So nothing it installs carries the "Example" marker, and there is no uninstall: what was installed is deleted like anything else.
- "Installed" is worked out from content: a preset's content hash, a type's slug. An entry reads as installed only while all of it is there. If the catalogue's content later changes (Countries is rebuilt from `shared/data/iso-data.json`), the entry reads as not installed and offers a fresh copy. That is accepted.
- Collisions are skipped, not merged: an identical preset or a taken slug is skipped and counted, and a same-named preset with different content installs alongside the existing one.
- Entries keep a stable `id` written in their JSON, not derived from the title, so later source links (#233) can key on it. Permissions are `catalogue:entry:read` and `catalogue:entry:install`; both are token-grantable.
- The install route is `PUT /catalogue/{entry_id}/installation`, idempotent like the examples one, and the list response wraps its array in `catalogue` so the API linter's collection rule holds without raising the baseline.
- A failure part-way through an entry leaves what was created in place. Installing again is safe and finishes the job.

**Rationale:** per-user presets (previous entry) left no way for a person to get the old built-ins back. The catalogue is that way, kept apart from example packs because starter types are meant to be kept and example content is meant to be removed. It must ship in the same release as per-user presets.

**Update (2026-11-15, #347):** a catalogue item type may carry `attributesSchema`, `icon` and `colour`, as an example pack's types can. They're optional and are checked by the same type creation an install already goes through. _Storage locations_ uses them: a Location type (Kind: Room, Shelf, Box, Drawer, Cabinet; Notes) with the same _Located in_ / _Contains_ relationship as the starter types. Whichever entry is installed second skips it, so both share one relationship. Nesting, the path ("room › shelf › box"), the contents view and searches "anywhere inside" come from relationships with a direction in general, with nothing location-specific.

## Remembered browsers and the device cookie (2026-11-14)

**Decision:** a successful sign-in, first-run setup or password change sets a second HttpOnly cookie (`MENAGERIST_IDENTITY_DEVICE_COOKIE_NAME`, default `menagerist-device`, with the same `__Host-Http-` prefix and attributes as the session cookie) that remembers the browser for the account. A `devices` row holds only the hash of its secret, the account and the browser's user agent and platform. Each session links to the device it was started in, and the account page lists devices rather than sessions. It stops targeted lockout: anyone who knew a username could lock that account by failing on purpose, and the real user could not tell why.

**Choices that are not obvious:**

- A browser presenting a live cookie for the username it signs in as is counted on its own throttle key (`ThrottleKind.DEVICE`, `MENAGERIST_IDENTITY_SIGN_IN_DEVICE_ATTEMPTS`, default 20) **instead of** the username key, not on the username key with a higher limit. With a shared counter, someone else's failures would still reach the higher limit and lock the remembered browser too. The per-address limit applies as before, and the device limit is finite so a stolen cookie is no free pass.
- The cookie is looked up by its hash before anything about the account is known, and counts only when its owner's username equals the one typed. An unknown username, another account's cookie and a made-up cookie all fall back to the username key, so nothing about the throttle depends on whether the account exists. Nothing depends on the client address or proxy headers either.
- Signing in again on a remembered browser ends that device's older sessions: the browser held one session cookie, so they could no longer be used. A browser shared by two people gets a new device for the second account, replacing the cookie.
- Signing out keeps the cookie. A password change, a reset and disabling the account forget all of the account's devices (a change remembers the current browser afresh); "Sign out all other devices" and revoking a device (`DELETE /me/devices/{device_id}`) forget the others. Devices expire `MENAGERIST_IDENTITY_DEVICE_TTL_DAYS` (default 365) after their last sign-in and are purged by the credentials clean-up job. The `devices` table is skipped in backups, like sessions.
- Whether the app ran installed or in a browser tab (`X-Client-Display-Mode`, sent by the frontend on every request) is stored on the **session**, not the device. On Android and desktop an installed app shares cookies with the browser, so both are one device; on iOS it has its own cookie store and becomes a device of its own. The value is a label and nothing trusts it.
- Sessions started before this change have no device; `GET /me/devices` lists each on its own (`id` null), ended through `DELETE /me/sessions/{id}`.

**Not chosen:** counting the username limit per (username, address), which stops targeted lockout but lets a distributed attack guess one account from many addresses; and exempting addresses that signed in before, which shared networks inherit and which behaves differently for existing and unknown accounts.

## Following a relationship through several hops (2026-11-15)

**Decision:** `NodeRepository.reach(start_id, relationship=, direction=, max_depth=, scope=)` returns the items reachable by following one relationship type, `out` (the current item is the source) or `in` (it is the target), as `Reached(node_id, depth)` ordered by depth then id. The start item is never returned and each item appears once, at its shallowest depth. `max_depth` runs from 1 to `MAX_REACH_DEPTH` (25); anything else is an `InvalidReachDepthError` (400). Only live connections owned within the scope and live items within the scope are walked, so a deleted, other-owner or unseen item (or a deleted connection) ends that branch and nothing beyond it is reached. Items have no archived state, so that case does not arise.

**Rationale:** the method sits on the node repository, not the edge repository, because it needs the items as well as the connections (the in-memory edge repository has no item store, while the in-memory node repository already reads the shared edge store). Postgres runs it as one `WITH RECURSIVE` over `edges` joined to `nodes`, with partial composite indexes on live connections by `(type, source_id)` and `(type, target_id)` so each hop is an index lookup. The in-memory twin is a breadth-first walk with a visited set, and one scenario table (`test_node_repository_reach.py`) runs against both.

**Tradeoff:** a recursive CTE cannot see the items it has already visited, so loops are bounded by the depth cap, not detected, and the outer query keeps each item's shallowest depth. The recursion uses `UNION`, so a repeated `(item, depth)` row is dropped as it is produced; a ladder of two-way branches 25 deep therefore costs items times 25 rows, not one row per route, and a loop does at most 25 steps. That is acceptable for personal collections and avoids a procedural cycle check in SQL. A connection cannot join an item to itself (a domain rule), so self-loops cannot occur. Following both ends of a relationship at once is deliberately not offered, and multi-hop is refused for non-directional relationships, because the direction would be ambiguous.

## Contents and path of an item (2026-11-15)

**Decision:** `GET /nodes/{id}/contents?relationship=&depth=&after=&limit=` lists what an item holds (default depth 1) and `GET /nodes/{id}/path?relationship=&depth=` lists what holds it, outermost first (default depth 25). Both need a live, directional relationship type: an unknown slug is 404 and a relationship with no direction is 400. Contents come as `{item, depth}` entries ordered by depth then id; `after` is the id of the last entry of the previous page and the `Link` header carries it on. The path is a flat list, so an item held in two places lists both holders at that distance in id order.

**Rationale:** the cursor is a position in the (depth, id) order, found by id in the reached list, because the order is not by id alone. A cursor whose item has since gone gives an empty page rather than restarting. The whole reach is computed on each page (at most `MAX_REACHED` items); pages are cheap slices, and a cached cursor would go stale as connections change.

**Update (2026-11-15, #347): which end holds.** A relationship type has a `holder` of `source` (the source holds the target, as _Contains_), `target` (the target holds the source, as _Located in_) or `none` (the default; neither holds the other, as _Published by_). Contents and path follow the relationship in the direction `holder` gives, and refuse one that holds nothing with a 400 (`RelationshipHoldsNothingError`, which replaces the no-direction error, since a relationship with no direction can't hold). Before this, both reads assumed the source held the target, so "Game _Located in_ Box" showed the box inside the game, and every directional relationship was offered on the item page. The item page now offers only relationships that hold, each worded from that item's end: a box reads _Contains_ and the game _Located in_. Only a relationship with a direction may hold. The domain checks this before changing anything, and `ck_edge_types_holder` backs it up. The migration sets `target` on existing _Located in_ and _Part of_ types, which come from the starter types, and the starter types now ship with it. Bundles, example packs and catalogue entries carry `holder`; a file without it reads as `none`. The examples' content hash includes `holder` only when it isn't `none`, so types installed before the change don't read as edited.

**Limits on multi-hop work:** a reach that finds more than 10,000 items, or any multi-hop statement that runs past five seconds (`WALK_TIMEOUT_MS`, set for that statement only), fails with a 400 asking the person to follow fewer steps. Searches only take the time limit when a connection condition has `depth` above 1.

## Items and collections in a bundle file (2026-11-15)

**Decision:** `menagerist-bundle` version 3 adds `items`, `connections` and `collections` to the sections version 2 has. Versions 1 and 2 still import; export writes version 3. The sections are the ones `Bundle` already holds and the pipeline already plans and applies (#456), so this adds a codec and a read side for export, not new import machinery.

**Choices that are not obvious:**

- An item's ref is its id, as for types. It names its type by `type_ref`, which is `null` for an item with no type (the app allows those; example packs still require a type). Exporting items always writes their item types and the saved lists those use, so the file imports on its own.
- A connection is written only when both ends are in the file, and its connection type comes with it. Connections to items outside the file are left out. A connection whose type no longer exists is left out too, and an item whose type no longer exists is written with no type.
- A manual collection lists `item_refs` and brings those items. A smart collection keeps its `definition`, which names types by slug and fields by key. Two conditions cannot travel: a condition on another collection, and a connection to one specific item. The export of its conditions is refused, naming the collection and the condition, as example packs refuse them, rather than writing a collection that behaves differently; a snapshot is the way out.
- A collection also carries its chosen `summary` (the totals shown on it, up to ten measures) when it has one; none given stays automatic on the other side. It is carried as written, so a total that names a saved field (`origin`) by id finds no such field elsewhere and shows no value until it is changed.
- A file records when and by which version it was made: `exported_at` (UTC, to the second) and `app_version`, in the header, written by every export. Both are optional on read and read leniently (a missing, malformed or over-long value is dropped, a time with no zone is taken as UTC), so version 3 stays version 3 and older files import as before. They are shown and never acted on: the import preview says when and by which version the file was made, and warns when `app_version` is a later release than the running app (`shared_kernel/version.py`, PEP 440 as the update check reads versions). Downloads carry the day in their name, in the browser's zone. The key is `exported_at`, not the backups' `created_at`, because a bundle is an export, not a snapshot of the instance.
- A smart collection is exported as its conditions or as a snapshot (#1663). A snapshot is a manual collection of the items it matches when the file is made, found by running its stored search with collection conditions understood (the export's read store is the search one, so "in another collection" matches rather than silently finding nothing), with those items, connections and types so the file stands alone; its chosen totals stay, its conditions do not. `snapshot_collection_ids` on the export asks for it, and a collection is in that list or `collection_ids`, not both. `GET /bundles/export/collections/{id}/options` says whether a collection is smart and why its conditions cannot travel, so the collection page's Export opens a choice for a smart one (conditions disabled with the reason, snapshot preselected) and goes straight to the file for a manual one. A manual collection with nothing in it is now a valid file entry, since an empty snapshot is one; a collection that gives both `item_refs` and a `definition` is still refused. The format does not change. Carrying a condition on another collection as a ref in the file is left for later.
- Exporting a collection asks for it by id (`collection_ids`). A manual collection brings its items, their types and the connections between them; a smart one brings nothing else, as it holds no items. Importing a file creates its collections for the person who imports it.
- Exporting the items a smart collection matches is a separate action. It writes today's items, their types and lists, and no collection, so it works for any smart collection.
- Items have no unique name, so an import never skips an item: importing a file twice adds everything twice. The preview counts what will be added, which is the safeguard.
- An item whose type was skipped because the slug is taken is added under the existing type only if its fields match the file's. If they differ, the plan reports a blocker rather than adding items under a shape they were not written for.
- Limits are the example-pack ones, held by `Bundle` so every source shares them: 500 items, 2,000 connections and 100 collections for an example pack. A file has its own, larger limits (see "An export has no limit").

The Items import page takes these files as well as a CSV (2026-12-25). Before that, exported items could only come back through the Saved fields page, where nobody would look. The file names its own types and fields, so it goes straight to the preview.

**Pictures and files** came later, in a zip beside the JSON (see "Exported items carry their pictures in a zip beside the plain file").

**Rationale:** #471 asks for Export on item and collection screens. Types alone were the part that needed no format change; items and collections need the format settled first, and the open question was what an import does with things that have no unique name.

## Field conditions across item types (2026-11-15)

**Decision:** a field condition names exactly one of `type` (a field of one item type), `field_kind` (key K of that kind on any item) or `origin` (every type field copied from that saved field, with no `key`). Either cross-type form may name a table column with `sub_key`. Only `type` may compare with another field. Before resolution, `expand_field_scopes` (`graph/application/field_scope_expansion.py`) rewrites each cross-type condition into an `or` of one-type leaves taken from the current schemas: every live property with key K and kind T, or with `x-menagerist.origin.preset` equal to the id. A `field_kind` condition without a column also keeps itself as a leaf for the item's own overlay. The pass runs in `prepare_query` and on each inlined smart collection, so a type added after a smart collection was saved is matched without re-saving it.

**Rationale:** wishlist status (#241), acquisitions (#349) and set completion (#346) all need "the same field on every type". Saved fields are copied into each type with that type's own key, so a one-type condition can't say it once. Rewriting into conditions the adapters already run keeps SQL, the in-memory evaluator and the scoped `!=` / `not_in` semantics unchanged. Keys are slugged from the title, so copies of one saved field normally share a key, and `field_kind` covers them along with fields made by hand. `origin` is the exact form for when keys differ (`status_2`).

**Rulings:**

- A cross-type condition that reaches no field stays as written and resolves as stale **without** a warning, as for R15: a later type may match it.
- The operator and value are checked once against the named kind (`field_kind`). For `origin`, only copies whose kind accepts them are kept. When none do, the query is refused at the condition's path.
- `origin` reaches type fields only. A copy in an item's own overlay has a key that varies per item, so it can't be one SQL test. Such copies are still found by `field_kind`.
- No sorting by a cross-type field, and no field references from one.

**Not chosen:** matching on the visible name (a rename would silently drop a type from stored searches; names aren't unique), a stored status column (status is a field like any other), and a pack-shipped search that lists one condition per type (it misses types added later).

**Content (#241, #349):** the catalogue ships two saved fields: _Status_ (choice: Owned, Wanted; no default, so unset reads as owned and nothing needs backfilling) and _Acquisition_ (a table of Date as a partial date, Price, Source, How (Bought, Gift, Inherited, Traded) and Notes; one row per time it was got). _Acquisition_ replaces the single-row _Purchase details_ field group. In the Board games packs, the game type's _Price paid_ becomes an _Acquisition_ row and gains _Status_. _Wishlist_ becomes a smart collection, `{"kind": "field", "field_kind": "choice", "key": "status", "op": "=", "value": "Wanted"}`, so it also lists the person's own types with a Status field. It uses the key and kind form, not `origin`, so it doesn't depend on which saved field a type's Status came from. A table field still can't be a card highlight, so the latest acquisition isn't shown on cards yet (follow-up).

## Source links (2026-11-17)

**Decision:** an import from a source that can be run again records a link per owner, in `transfer`: source name, entity kind, the source's key, the entity's id, a hash per field as last imported, and when. The `source_links` table has a unique index on (owner, source, kind, key), and the `SourceLinkRepository` port has an in-memory twin as usual. A `Bundle` may name a `source` (`BundleSource`: a name and an optional `key_field`), and each `BundleItem` may carry a `source_key`; a bundle with keys and no source is refused. Planning (`plan_bundle`) uses the links when the caller passes `BundleExtras(links=..., owner_id=...)`:

- a key with a link whose item still exists is `unchanged` ("Already imported from lddb.");
- a key with no usable link, whose `key_field` value is held by exactly one of the person's items of that type, is `unchanged` and will be linked, not changed;
- more than one such item, or a key repeated within the file, is `ambiguous`; nothing is merged silently.

Applying creates the link for each item it creates or matches, and re-points a link whose item had gone, so a second run of the same file creates nothing.

**Choices that are not obvious:**

- Links are a table of their own, not more ledger. The run ledger is a JSONB list inside a run, which can't answer "which entity has this key" or enforce one link per key, and the run history is meant to sit on top of links, not hold them.
- `ambiguous` is a plan action of its own (added to the API's `PlanAction`), not a `conflict`: a conflict stops the whole bundle, and one reissue sharing a UPC should not stop four hundred other rows. The row is skipped with its reason; connections to it are left out and collections drop it. Re-running is safe because linked rows plan as `unchanged`.
- A hash per field, not a snapshot. #234's three-way comparison only needs to know whether a field changed since the last import. `fields` is JSONB, so values can be added beside the hashes if conflict messages need "was X".
- The key field may be `name` or an attribute. Matching is exact and case-sensitive, string attributes only (a number in the file is read as its text), and only items of a type: an untyped item is never matched.
- `source_links` is KEEP in instance backups and travels in the personal export and import, after the other tables, owned by the importer with the item ids unchanged (the import keeps ids). Without it, a re-import on another instance would plan those items as new and duplicate them. The table is optional on import (`OPTIONAL_TABLES`), so an export made before links existed still imports.

**Not in this version:** nothing yet supplies a `source`, so `ImportBundle` ignores keys until #238's codec does; wiring the repository into the import use cases needs a unit of work they don't have today. Updating linked entities and noticing rows gone from the source is #234. Connections between items that already exist are not de-duplicated on a re-run. The frontend's plan summary does not list `ambiguous` rows; #238's preview must.

**Rationale:** #233 asks for imports that can be run again without duplicating or overwriting; #238 (CSV/JSON import) and #234 (updating from a source) both need to find "the entity this row became".

## Importing a CSV into one item type (2026-11-17)

**Decision:** `POST /imports/items/inspect`, `/plan` and `""` (#550) read a CSV on the server and turn it into items of one existing item type through the transfer pipeline. The file travelled with every call (multipart: `file`, `item_type`, `mapping`, `list_separator`); since #552 it is uploaded once and named by id instead (see "Large CSV imports" below), and the use cases are unchanged. `InspectItemImport` returns the headers, the first five rows, the row count, the type's fields and a suggested mapping (a header matches a field by key or title, ignoring case, spaces, hyphens and underscores; `title`, `notes` and `tags` match the item's name, description and tags). `PlanItemImport` and `ImportItems` convert every cell, build a `Bundle` of one item type and its items, and call `plan_bundle` and `apply_bundle`; the run plans again, so a stale preview is harmless.

**Choices that are not obvious:**

- The server parses, with the standard library's `csv` module, so large files, pictures and a later command-line import share one set of rules; the browser only uploads. The first slice is stateless, capped at 10 MB and 5,000 rows (`transfer/domain/tabular.py`); #552 raised the caps to 50 MB and 50,000 rows with a stored upload run on the worker (below).
- One bad value blocks the run. Each problem is a plan blocker (`InvalidCellError`) naming the spreadsheet row (the header is row 1) and the field, such as "Row 14, Signed on: '19th Aug' is not a date, use 2019, 2019-08 or 2019-08-19." Twenty are listed, then "and N more problems." A row with a problem is left out of the planned items. Skipping bad rows and importing the rest waits until a re-import is safe (#556).
- Values are converted by the field's shape (`transfer/application/cell_values.py`): text as written, numbers, yes/no (`yes`, `y`, `true`, `1` and the opposites), a choice matched to an option ignoring case, several choices split on a separator, a date as `YYYY-MM-DD`, a partial date as `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, each read from text by the shared date reader (see "Dates are read from text in one place"). A blank cell leaves the field out. After conversion the value is also checked against the type's own schema, so a rule such as a maximum length is reported as a problem too.
- The graph module describes the type's fields (`GraphTarget.item_type_fields`) and checks values (`check_item_attributes`); `transfer` does not import it. Money, duration, quantity, list, checklist, table, cron and opaque fields are reported as "cannot be imported yet", and mapping a column to one is refused.
- The item type must exist; the import never creates one, and the preview leaves the type out of what it lists as added. A bundle takes its own `item_limit`, which this import raises to the row limit; the default stays 500.
- It reuses `transfer:bundle:import`, so no new permission or token grant. Domain validation errors are a 400 as elsewhere; a mapping that is not valid JSON is a 422.
- The run response is `items_added`, not `created`, because the API linter reads a property named `created` as a date.

**Not in this slice:** JSON, pictures, connections, a key column and re-import, saved mappings, export and large files; they are sub-issues of #238 (#552 to #558). Sample rows and plan entries do not yet carry links, so running the same file twice adds every item twice until #556.

**Rationale:** #238 asks for a spreadsheet importer that every other importer builds on. The conversion and the plan are the same whatever reads the file, so the first slice keeps the file reading small and puts the rules where later sources can reuse them.

## Promoting a per-item field across its item type (2026-11-20)

**Decision:** `PromoteExtraSchemaField` (#573) moves a field from every item of the type whose `extra_schema` overlay defines it, not from one item, in one transaction: the type gains the property, each overlay loses it (and the key leaves the overlay's `required` list), and values are untouched. `POST /nodes/fields/{key}/promote` with `node_type_id` starts from the type and uses the definition most of the items share, or, with `from_item`, that item's definition (the separate item route went in #1795). `GET /nodes/fields?type=` lists one type's per-item fields with their counts, which the item type editor shows as "Extra details on its items", each with "Add to item type".

**Choices that are not obvious:**

- One item at a time cannot work: the type and an overlay may not both define a key (`merge_attribute_schemas`), so promoting one item left every other item with the key failing validation on its next edit.
- The same field means the same key and kind. When some items keep the key as another kind, the promotion is refused, naming how many, rather than leaving those items to collide with the type. Choice and multi-choice options are combined from every item, so no stored value stops being an option; other differences (a title, a rule) follow the chosen definition.
- The items are gathered 500 at a time and saved in the same transaction; no background job until #552 adds them.
- The overlays are edited directly rather than through `UpdateNode`, so the use case checks `Content(graph:item:write)` itself: a token still needs both `graph:type:write` and `graph:item:write` (R8).
- The hint is a quiet list in the type's editor, never a banner (design §16b: "do not automatically formalise them or nag the user"). It lists only fields with a recorded kind, as `GET /nodes/fields` always has.
- The editor's schema state is updated with the promoted property and the schema editor remounted, so a Save after promoting keeps the field instead of writing over it.

**Rationale:** #572 keeps unmatched CSV columns as per-item fields, putting the same field on thousands of items; promoting them must be one action.

## Keeping CSV columns as the items' own fields (2026-11-20)

**Decision:** A column of a CSV import (#572) can be kept as an extra field on each item instead of matched to one of the type's fields: a mapping entry carries `extra: {key, title, kind}` and a null `target`. The type is not changed; each item gets the field in its `extra_schema` overlay, and #573's promotion moves it onto the type later, for every item at once. `POST /imports/items/inspect` returns `column_kinds`, a kind for each column.

**Choices that are not obvious:**

- Six kinds: text, number, yes/no, date, partial date and choice, the ones the import already converts. The server writes each definition the way the item page's Add field does (`transfer/application/extra_columns.py`), so a kept field looks like a hand-made one.
- The client makes the key, with the same `generateFieldKey` as Add field, unique among the type's fields, the built-in targets and the other kept columns. The server refuses a key the type already has, one used twice, one that is not lowercase letters, digits and `_`, `__proto__` and `constructor`, and more than 50 kept columns (an item's extra field limit).
- The kind is guessed on the server, from every row, with the import's own converters: the first of number, yes/no, date and partial date that takes every value, else text. A year column is a number. Choice is never guessed.
- A choice offers the column's different values in the order they first appear, up to 50; past that the mapping is refused with "keep it as text".
- An item gets the field only when its cell has a value, so a sparse column does not leave empty fields on most items. The values are checked by their own definition; the type's schema checks only the type's fields.
- The end-to-end backends turn the per-person import limit off (`MENAGERIST_RATE_LIMIT_IMPORTS_PER_MINUTE=0`): every spec signs in as the same person, so ten imports a minute were shared by the whole run.

**Rationale:** A spreadsheet often has columns the type has no field for. Keeping them means the person sees the data before deciding it earns a field on the type, instead of leaving the import to change the type first.

## Suggestions use the browser's own list, and a suggested field name joins that field (2026-11-20)

**Decision:** `suggest-input.svelte` is a text input with a native `<datalist>` (#680). It replaces the floating list of values used before on an item's text fields, and offers names in two places: the import's "Detail name" for a kept column and the item page's "Add field". A name offered there is an extra detail other items of the type already have (`GET /nodes/fields?type=`); choosing it, or a column header that matches it, reuses that field's key and kind, so the values join it and #573's promotion later moves them together. Choosing another kind breaks the match and makes a new key.

**Choices that are not obvious:**

- A datalist, not a custom combobox: the browser handles the keyboard, screen readers and phones, and a click on another field can never pick a suggestion (the flaw behind #677). The "used 12 times" counts go; the server's order, most used first, stays.
- Values are fetched when a field gets focus (the most used) and again 250 ms after typing pauses (matches), and kept per field.
- An input with a `list` is a combobox to assistive technology and to Playwright's `getByRole`, so tests find these fields by label.
- Without the joining, typing "Signed?" next to existing "Signed" details made `signed_2`: a second field that promotion could never merge.

## Recognising CSV rows imported before (2026-11-21)

**Decision:** A CSV import may name a key column (#556): `key_field` on `POST /imports/items/plan` and `POST /imports/items`, which is `name`, a field key the mapping fills, or a kept detail's key. The bundle's source is then `csv:{item_type}:{key_field}` with `require_keys`, each row's source key is its cell in that column (NFC, trimmed, runs of spaces collapsed; case counts), and planning and applying share one `BundleExtras` with the person's links. `PlanItemImport` is a query over `TransferRepos` and `ImportItems` a command over `TransferUnitOfWork`, which commits the links once the items are made.

**Choices that are not obvious:**

- An item deleted after it was imported stays deleted: its row is `skip` with `deleted` set, "You deleted this after importing it.", and is created again only when its key is in `restore`, sent with both the plan and the import. Before this, a link whose item had gone fell through to the hand-made match and was created again; no production source relied on that.
- A row with an empty key cell is `skip`, "No key.", when the source sets `require_keys`; other sources keep "no key, so created". `skip` (#555) is what is left out with a reason; `unchanged` is only what the person already has, and `ambiguous` what names more than one entity.
- A recognised row names the item it matched (`matched_id`, `matched_name`) and lists the fields whose value in the file differs from the last import (`changed`, as field-hash keys). Nothing is written to it; updating is #234. Its reason is "Already imported.": the source name is an identifier, not copy.
- Every keyed plan entry carries its `source_key`, and one left out because it was deleted carries `deleted`, so the page can offer it back by its key without parsing the file or matching on reason text.
- The graph targets commit each item in its own transaction, so links cannot share one with the items. If an import fails part-way, the next one finds the items it made by their key field's value and links them, so nothing is duplicated; a key kept as a number finds an item holding that number or its text. Imports made before this recorded no links and are found the same way; there is no backfill.

**Rationale:** A collector's sheet is imported more than once, after adding rows or in parts; the second run must add only the new rows and must not undo a deletion made in the app.

## Connecting CSV rows to items by name (2026-11-21)

**Decision:** A CSV import may connect up to five columns (#555), sent as `connections` (column, relationship type, the other item's type, which end the row is, and `create` or `skip` when no item has the name). Each name becomes a bundle item with `lookup` set, ref `named-{n}`, and each non-empty cell a `BundleConnection` to it; the planner finds the item by name within its type, ignoring case (`find_items_by_field(..., ignore_case=True)`), and creates it from the name alone only when none matches.

**Choices that are not obvious:**

- Names that differ only in case or spacing are one item, made once with the first spelling. Two items of yours with the name make it `ambiguous`, and its connections are left out (`skip`) rather than guessed.
- A name is looked up only when a connection would join it to a row that is imported; a row left out (no key, deleted), or a connection you deleted, makes nothing for its own sake. A name whose connection an earlier import made finds the item at that connection's end, so renaming the item does not make a second one.
- A connection is made once: it is `unchanged` when an earlier import made it, the file repeats it, or you already have the same type between the same items in the same direction (`connection_exists`), and `skip` with `deleted` when you removed one an earlier import made. Its source key is the row key, the column and the name as written, case-folded, joined with `\x1f`, so renaming the item does not bring a deleted connection back. Without a key column nothing is recorded, and `connection_exists` alone stops repeats.
- A type's required fields are advisory in the graph, so an item made from its name alone is not refused; no blocker is needed for it. The rows and the items they name may not pass 5,000 created items together.
- Relationship and item types the import builds on are never created and are left out of its preview.

**Rationale:** A row often names other things, such as who signed it and where it was got; they become connections to real items rather than text, and importing again neither repeats them nor undoes a deletion.

## Limiting which item types a connection type joins (2026-11-25)

**Decision:** A connection type has `source_types` and `target_types`, lists of item type slugs allowed at its source and target ends (#744). An empty list is no limit, so existing types behave as before. `CreateEdge` and `CreateEdges` refuse an item outside a limit with a 400 (`ItemTypeNotAllowedError`) naming the end, the allowed types and the item, and `CreateEdges` checks every new target before writing, so a bad one creates nothing. With `reverse`, each target is the start of its edge, so its limit is the source end's. Bundles, example packs, catalogue entries (`sourceTypes`, `targetTypes`) and backups carry the lists, and a file without them reads as no limit.

**Choices that are not obvious:**

- An item with no type never satisfies a limit; it passes an unlimited end.
- Existing connections are left alone and flagged, not refused: the item page marks one whose items no longer fit "Doesn't fit", and `CreateEdges` does not recheck a target that is already connected. Changing an item's type is never refused because of a limit.
- The lists hold slugs and nothing follows an item type's deletion: the editor shows a slug with no item type as "no longer an item type" so it can be removed, and no item matches it.
- The pickers apply the same rule on the client (`$lib/connection-limits`), and the server stays the authority. Bulk Connect checks only the shared item, because the dialog holds the selected items' ids but not their types; the server refuses the rest.
- Limits are by item type only, not by tag or collection.
- The examples' content hash includes a list only when it is not empty, so types installed before the change do not read as edited.

**Rationale:** A wrong pick (a person as the thing signed, a box as the signer) made a connection nothing caught; the type's own meaning now says what it can join, and the pickers stop offering the wrong ones.

## Large CSV imports: a stored upload run on the worker (2026-11-24)

**Decision:** a CSV is uploaded once (`POST /imports/items/files`, the raw `text/csv` body, up to 50 MB and 50,000 rows) and kept privately at `<media path>/imports/<owner>/<id>.csv`, with an `ItemImport` row (`transfer/domain/item_import.py`, table `item_imports`) recording its status. Inspecting and previewing name the file by id and run in the request, as before. `POST /imports/items/files/{file_id}/import` stores the options on the row, marks it `queued` and asks for the `transfer.item_imports` job through `JobQueue` (#737), answering 202. The job is also scheduled every 15 minutes, in case that request was lost (2026-12-04). The job's run (`RunQueuedImports`) works through every queued import, each as its owner, and writes progress to the row, which the owner reads with `GET /imports/items/files/{file_id}`.

**Choices that are not obvious:**

- The job takes no arguments: the queue is the module's own rows, and a run drains it. Requests share one waiting run, and a request made while a run is going queues one more behind it, so no import is stranded. Runs of a job never overlap, so imports run one at a time across the instance, in turns between people (`turn_order`), not strictly oldest first, so one person's five files cannot hold everyone back. The status says how many imports run first (`ahead`).
- Because runs never overlap, an import still `running` when a run starts was interrupted (the worker stopped), so it fails with a message to run it again. No heartbeat column is needed.
- Each import runs as its owner as they are now: identity's `GetAccountRole` (bridged as `ImportActors`) gives their current role, capped by the grants of the token that queued it, so a disabled account imports nothing and a read-only token cannot widen itself on the worker.
- The worker plans the file again as it starts, as the in-request import does, so a stale preview is harmless; a blocked plan fails the import with the preview's message. A failure that is not a domain error shows a generic message, so paths and internals never reach the person.
- The file is removed when its import ends either way; rows and never-imported files expire after `MENAGERIST_TRANSFER_IMPORT_TTL_HOURS` (24) through the scheduled `transfer.prune_imports` job. A queued or running import is never pruned. `item_imports` is SKIP in backups, as the files are not in them either.
- Even an administrator sees only their own uploaded files: they hold personal data.

The import page uploads the file once, as it is chosen, and follows the import's progress; leaving the page does not stop it, and a file the person moves on from is deleted. The multipart routes that took the file with every call (#550) are gone, so these are the only CSV routes. The `X-Filename` header is percent-encoded, as a header holds only Latin-1.

**Not in this slice:** running several imports at once, and checking a 50,000-row preview's values in one batch, wait until waits or previews are measured to be slow.

**Rationale:** #552 asks to import files too big to send with every call and to keep an import running after leaving the page. The run is the same `ImportItems` as before, so nothing about converting or planning rows changed.

## Parent types: an item type may be a subtype of another (2026-11-25)

**Decision:** An item type has an optional `parent`, the slug of another of the person's types (#320, #766). No parent is the default, so every existing type stays top-level. `POST /node-types` and `PATCH /node-types/{id}` accept it (`null` clears it) and the type responses return it. Items are unchanged: they still name one type by slug, and may name a parent type itself.

**Rules**, kept in `application/parent_type.py` because they need the other types:

- **One level.** The parent must exist and have no parent of its own, and a type that has subtypes cannot be given a parent. The refusal is a 400 naming why.
- **No clashing keys.** A subtype's fields may not reuse a key its parent defines, and a parent's fields may not gain a key one of its subtypes has. One key keeps one definition, which the item-level merge (`merge_attribute_schemas`) already assumes.
- **A parent with subtypes cannot be deleted** (a 409 naming them), by `DeleteNodeType` and by `DeleteUnusedNodeType` (example-pack removal). Deleting a subtype is as before.
- A type cannot be its own parent: the domain refuses it and `ck_node_types_not_own_parent` backs it up.

**Choices that are not obvious:**

- The parent is a slug, not an id. Items and types already refer to a type by slug, which is unique per owner (an item type's is immutable; a connection type's can be renamed, see below), and the rule above means a parent is never deleted while something names it.
- The checks run before anything changes, so a refused update leaves the type as it was.
- Inherited fields, filtering, packs and the editor come in the next slices; this one is the model and its rules. Until fields are inherited, a refusal is the only answer to a clash. Later slices add merge and keep choices for attaching and detaching (#775).
- Names: item type, parent type (has subtypes), subtype (has a parent), top-level type (no parent, used only where a subtype has to be told apart). "Kind" is not used, because the design guide reserves it for a field's kind.

**Rationale:** Memorabilia with Poster, Photo print and Action figure, or Music media with Vinyl, CD and Cassette, share a base of fields and want to be listed together; a one-level parent covers that without the cost of a free tree, which no collector case here needed.

## A subtype uses its parent's fields: the effective schema (2026-11-25)

**Decision:** The server resolves what a subtype uses into an `effective_schema` on the item type's responses (`GET`, list, `POST`, `PATCH` and `GET /node-types/{id}/subtypes`), and item create and update validate against it (#320, #767). `attributes_schema` stays what the type itself defines, which the type editor edits; the frontend reads the effective one through `effectiveSchema()`. A type with no parent answers with its own schema as the effective one.

**How a subtype's settings combine with its parent's** (`effective_schema` in `application/schema_meta.py`; an item always presents itself using its own type, resolved with inheritance):

- **Fields:** the parent's first, then the subtype's own.
- **Required:** the union.
- **Layout:** the parent's sections, then the subtype's.
- **Archived:** a flag on the field, so a parent's archived field stays archived on every subtype.
- **Highlights:** each list (`card`, `connection`) is the parent's unless the subtype sets one of its own, which replaces it entirely, even when empty. A subtype may highlight an inherited field, so the highlight check (`check_meta_shape(..., inherited=...)`) sees the parent's fields. The limits stay 3 and 2.
- **Anything else** (`$schema`, version): the subtype's, else the parent's.

**Choices that are not obvious:**

- The merge lives in `schema_meta.py` because that is the one module that reads `x-menagerist`, and it is one function so the server and the client cannot drift.
- The type entity carries two derived values, `effective_schema` and `parent_updated_at`. They are never stored. A type with no parent comes back from the use cases as stored; only a subtype comes back as a copy carrying them.
- The parent's last change is folded into the type's ETag (`etag_from_entity`'s `extra`), because a subtype's response changes when its parent gains a field while its own `updated_at` does not. Without it a cached subtype would be answered `304` with fields that are out of date.
- A key both a parent and a subtype define keeps the parent's definition. The rules refuse that, so this only guards data that predates them.
- A highlight on a subtype may name a field the parent later removes; such an entry is dropped when read (`normaliseHighlights`), as a dangling one already is.
- The filter and query builder read the effective schema too, so a subtype's field choices include its parent's. Matching a parent's items across its subtypes is a separate slice (#768).

## Attaching and detaching a parent: merge or keep, and nothing about an item changes (2026-11-25)

**Decision:** Giving a type a parent, taking it away, or moving it to another is one operation that works out its effect on the fields before saving anything, and the person chooses what happens at a clash (#320, #775). `PATCH /node-types/{id}` takes `on_clash` (`refuse`, the default, or `merge`) and `on_detach` (`keep`, the default, or `drop`). `POST /node-types/{id}/parent/plan` takes the same body and answers what would happen without saving: `allowed`, `reason`, and the keys that clash, merge, conflict, are kept or are archived, with the number of items. The preview and the update share one pure function (`plan_parent_change`), so what is shown is what is done.

**What each choice does:**

- **Attach, clash, `refuse`:** the change is refused naming the fields, as before.
- **Attach, clash, `merge`:** the parent's definition is used and the subtype's is dropped, with its place in `required` and the layout. A choice field's options become every option either side listed, in the parent's order then the subtype's new ones, so no stored value stops being a valid one. Only fields of the same kind merge (`field_kind`, shared with promoting a per-item field); a key defined as different kinds is refused even with `merge`.
- **Detach, `keep`:** the parent's fields, required, layout and highlights are copied onto the type (its effective schema becomes its own), so it uses exactly what it used before.
- **Detach, `drop`:** the parent's fields it lacks are added as archived fields, which are hidden and not validated but keep their values, so they can be restored.
- **Move:** a detach then an attach in one transaction, so what is kept from the old parent can merge with the new one's.

**Choices that are not obvious:**

- Items are never rewritten. They store values by key against their type's slug, so a field's definition moving between the parent and the subtype changes nothing about an item; round-trip tests (attach, detach, attach again) check each item's values are unchanged and still valid.
- A merge changes the parent, which other subtypes also use, so it only widens choices. It never removes an option or changes a kind.
- `keep` is the default because it loses nothing; `drop` is the tidy choice and stays reversible.
- The preview is a `POST` that changes nothing, so it can take a body of choices; it needs the same permission as the update, since it only previews what the person may do.
- Naming the parent a type already has is not a move: no fields are touched, whatever the choices.

## Searching by a parent type includes its subtypes (2026-11-25)

**Decision:** A query that names a parent item type also matches its subtypes, and one that names a subtype matches only that subtype (#320, #768). It holds for the item type filter, the advanced search, a smart collection that names a type and a sort on a type's field. "Has no item type" still means an item with no type at all.

**How:** the query is widened in the application layer each time it runs (`application/type_families.py`), before the evaluators see it, so the SQL and in-memory evaluators stay an exact match on slugs and cannot disagree about families.

- A type condition naming a parent also names its subtypes, for "is one of" and "is none of" alike. Naming no types is left alone.
- A field condition on a parent's field becomes an `or` of that and the same condition on each subtype, so every leaf still reads one type's field and the per-type resolution is unchanged.
- A sort on a parent's field reads its subtypes' items too. An ordering is one key rather than an `or`, so the family travels on the resolved query (`ResolvedQuery.families`) and both evaluators test membership of it.
- Fields are looked up in each type's effective schema, so a condition on a subtype may name a field it inherits.

**Choices that are not obvious:**

- Nothing is stored. A smart collection keeps naming the parent, so a subtype added afterwards is followed without saving the collection again, the same way a type added later is for a field condition across types.
- A subtype is found only through the caller's own types, so another person's type with the same parent slug is never followed.
- The query JSON is unchanged, so `shared/contracts/query-shapes.json` and the frontend are too. The contract pins structure, not what a condition matches.

## A type's parent travels in bundles, packs, the catalogue and backups (2026-11-25)

**Decision:** An item type's parent moves with it through `menagerist-bundle` files, example packs, catalogue entries and backups (#320, #770), so a pack can ship Music media with its subtypes and an export and import keeps the link.

- **Bundle and pack:** `BundleItemType.parent` is the `ref` of another item type in the same file, named the way an item names its type. The file version does not change: `parent` is an optional key, a file without it reads as no parent, and an export always writes it (`null` for a top-level type), as it does `holder`. Example packs take it from version 8.
- **Catalogue:** an entry's types use their slug as their ref, so `parent` is a slug.
- **The file is checked as a whole** when the bundle is built: a parent that is not in the file, a type that is its own parent, a parent that is itself a subtype, and a subtype that reuses a field key its parent has are all refused. A catalogue entry runs the same check when it is parsed, so a bad entry fails to load rather than at install.
- **Import creates parents before subtypes**, whatever order the file lists them in. A subtype created under a parent the person already has goes beneath that parent, which is kept as it is.
- **Export brings the parent** of any subtype asked for, so the file imports on its own, and names it by id.
- **Edit detection:** the content kept for an installed type gains `parent` only when set, so types installed before parent types do not read as edited.
- **Backups:** rows are copied whole, so the column travels; a backup from before it has none, and reads as top-level. A restored row's parent must be text in normalised slug form.

**Not checked on import:** whether a parent the person already has is itself a subtype, or shares a field key with the new subtype. That is the rule `CreateNodeType` applies, so the import stops with its message rather than repeating the check.

## A connection type's limit on a parent type covers its subtypes (2026-11-25)

**Decision:** An end limited to a parent item type accepts an item of that type or of any of its subtypes, and an end limited to a subtype accepts only that subtype (#320, #771). "Signed by" limited to Person takes a Collector subtype of Person; limited to Collector it does not take a plain Person. The server and the pickers apply the same rule.

- **Server:** `CreateEdge` and `CreateEdges` check each item against the limit, and its type's parent when it has one (`check_item_types_fit` takes a slug-to-parent map). The map is read from the item type catalogue only when the connection type has a limit, and once per request, so a batch of many targets costs one read. The error message is unchanged: it names the limit the person set.
- **Frontend:** `allowsItemType` and `fitsLimits` take the same map (`parentsByType`). The item page, bulk Connect and quick capture pass it. Bulk Connect no longer asks the server for a single allowed type when that type has subtypes, since that filter matches a type exactly.
- **Editor:** the limit picker lists every type as before, and says a chosen parent covers its subtypes.

**Choices that are not obvious:**

- The limit stays what the person typed; nothing is expanded or stored. A subtype added to Person later is covered at once, and a limit never drifts from the types it names.
- `EdgeType.fits` in the domain stays as it was: nothing uses it, and the domain cannot see other types, so the rule lives in the application layer where the types can be read.

## How a subtype is shown and picked (2026-11-25)

**Decision:** A subtype is shown with its parent wherever a type is chosen or named, and the pickers group a parent's family under its name (#320, #769). The parent comes first and a muted Lucide `ChevronRight`, hidden from screen readers, separates them: "Memorabilia › Poster". Where the room is small (a card, a narrow row) only "Poster" is shown, with the full name as its tooltip and "Poster, a subtype of Memorabilia" for a screen reader. Under a heading that already names the parent, just "Poster". A top-level type, or a subtype whose parent has gone, is shown as before.

- **Grouping:** both select kinds group for real. The combobox takes a `group` heading per item (search matches the heading, so typing a parent's name finds its subtypes) and the native select uses `<optgroup>`. A parent heads its own group and stays selectable as itself, so an item can be of the parent type.
- **Type picker:** types you have items in stay first, flat and biggest first, each subtype with its parent; the rest follow grouped by family, then "Other item types". A family is never split across two lists inside the rest, and no type appears twice.
- **Filters:** choosing a parent in a type filter includes its subtypes (#768), so its row reads "All Memorabilia" with the family's total count.
- **Text:** chips, headings and search results name a type through one helper (`typeNames`), which also gives the order that keeps a subtype after its parent in a row of every type.

**Choices that are not obvious:**

- The chevron is part of an item (`crumb`) rather than a character in its label, so it is a real icon in the combobox and chips, and a plain "›" only in text that cannot hold one (tooltips, a chip's words).
- The trigger always shows the parent, even when the list row, under its heading, does not.
- Every combobox draws its list through one component (`combobox-list.svelte`), so the single and multiple-choice pickers cannot drift: headings, a rule between groups, a subtype indented beneath its parent (`nested`), crumbs and counts are the same everywhere.

## The item type editor makes and unmakes a subtype, asking only when fields are at stake (2026-11-25)

**Decision:** The item type editor has an optional **Subtype of** select (a native select, being a fixed choice) listing the person's top-level types, with "None (a top-level item type)" to clear it (#320, #769). Picking a parent lists its fields read-only under "Fields from Memorabilia", each marked "From Memorabilia" in words, and says the subtype takes the parent's icon and colour until it sets its own. A type that has subtypes has the select disabled with the reason, since only one level is supported.

- **Asking:** changing the parent of an existing type first previews the change (`POST /node-types/{id}/parent/plan`, #775) and only asks when something is at stake. A shared field of the same kind asks "Merge the shared fields?". Losing a parent that had fields asks to keep them on the type or hide them. A move can ask both. A shared field of different kinds only explains, since nothing can proceed. A change that touches no fields saves without a question.
- **Wording:** the prompts speak of fields and items and never of "detach" or "clash". Taking a parent away is "Make Poster a top-level type", not "Remove Memorabilia", which reads as deleting it. Every prompt says items keep every value, and says so with the count when there are some.
- **Icon and colour:** a subtype is drawn with its parent's until it sets its own, each separately (`appearanceOf`), in the list, the pickers, cards, the item page and the editor's preview. It is never stored on the subtype, so changing the parent's reaches every subtype that has not chosen its own.
- **Item form:** a field a subtype gets from its parent carries a quiet "From Memorabilia" tag on its own line under the label. The item view and cards show nothing. The inherited keys are the effective schema's keys the type's own schema lacks, so no server change was needed.
- **List:** the item types page orders each subtype under its parent, indented, and shows a parent's subtype count. Deleting a parent that has subtypes is refused at once with their names, rather than after the undo window.

**Choices that are not obvious:**

- The inherited fields are listed above the editor's own fields, not inside the schema editor, so they cannot be edited or reordered there by accident. They do not link to the parent: the editor is a dialog with unsaved edits, so leaving it needs a discard question the link would not answer.
- The preview of a change uses the saved schema. A schema edited in the same save is checked again by the update itself, which refuses a clash the preview did not see, so the worst case is an error message and nothing saved.

## A field several subtypes share can move up to the parent (2026-11-25)

**Decision:** The parent type's editor lists the fields two or more of its subtypes each define the same way, and offers to add one to the parent (#320, #774). It is the counterpart of promoting a per-item field to its type, and reuses its rules for what counts as the same field.

- **Routes:** `GET /node-types/{id}/subtypes/fields` lists the shared fields (key, name, kind, the subtypes that define it, and any that keep the key as another kind) and `POST /node-types/{id}/subtypes/fields/{key}/promote` moves one. Both are read and write the same way as the type's other routes.
- **Same field** means the same key and the same kind, among the subtypes' live (not archived) fields. A field only one subtype defines is not listed.
- **Promoting** adds the field to the parent and takes it off every subtype that defined it, in one transaction. Items are untouched: they store values by key, and a subtype still uses the field through its parent. A choice field gets every subtype's options, so no stored value stops being one; any other difference follows the definition most subtypes share. If any subtype required it, the parent now does, so it applies to them all. The subtype's place for it in the layout goes.
- **Refused**, with the count, when some subtypes keep the key as another kind of field, since they could not sit beside the parent's. Also refused when a subtype has the key hidden (archived), naming it, since the hidden copy would clash. The list says which subtypes stop a field, and offers no action for it.
- **The editor** shows the list quietly, never as a banner, like "Extra details on its items". After promoting, the open schema gets the field and its required flag so Save keeps them, and the subtypes are read again.

**Choices that are not obvious:**

- The promotion edits the types directly rather than through `UpdateNodeType`. Updating the parent first would be refused for clashing with the subtypes, and updating a subtype first could be refused for highlighting a field that is not defined yet. It checks the resulting schemas itself, all before anything is saved.
- A field defined by a single subtype can be promoted through the route even though the list does not offer it, since moving it up is harmless.

## Three example packs show parent types (2026-11-25)

**Decision:** Three packs ship with a parent type and its subtypes: `music-formats` (Music media with Vinyl, CD, Cassette and MiniDisc), `film-formats` (Film media with Laser Disc, DVD, Blu-ray and VHS) and `currency` (Currency with Coin, Banknote and Token) (#320, #772).

- **Fields:** what every subtype shares is on the parent (artist, title and condition for music; title, year and director for film; country, denomination and condition for currency). Each subtype adds only what suits it, such as pressing and matrix for Vinyl or CAV and CLV for Laser Disc. No field key is on both, which the pack parser refuses.
- **Connections:** each pack has one connection type whose source and target are limited to the parent, so it covers every subtype (the limit rule above): _Remaster of_ links a CD to the vinyl it came from, _Same film as_ links a DVD to a Blu-ray, _Found with_ links a coin to a note.
- **Collections:** each pack has a smart collection filtered by the parent type, which finds every subtype's items (search by parent, above), so the grouping shows straight after installing.
- **Slugs** start with the pack id like any pack's, so the parents are `music-formats-media`, `film-formats-media` and `currency-money`. The packs sit with the base packs in the index, ahead of the add-ons.
- **A parent type may have no items of its own** when its subtypes do; the shipped-pack test counts a parent as used then. Its other test checks a subtype's values against the parent's fields as well as its own.
- **The foot observes from the scrolling container.** Pages scroll inside `#main-scroll`, and an `IntersectionObserver` rooted at the viewport ignores its `rootMargin` for a target inside a scrolling container, because the container clips it first. So the margin never applied: the list loaded only once its foot was nearly on screen. `ListFoot` roots its observer at the nearest scrolling ancestor (`scrollParent` in `lib/list-end.ts`).
- **It looks again when a page arrives.** An observer reports a change, not a state, so a foot still inside the margin after a page (a tall window, a short page) would have stopped there. The action re-observes when loading ends, and the list keeps filling until the foot is out of the margin or the list ends.
- **Not done:** a pack cannot name a parent in a pack it requires, so no add-on can make a subtype of a base pack's type (a games Expansion, say). The older packs that gained subtypes are in the next entry.

## The Parts, Comic con and Movies packs use parent types where a "kind" field stood in for them (2026-11-25)

**Decision:** Three packs that already had a catch-all type now split it into subtypes under it, so the shipped examples show parent types where they fit (#320, #788).

- **Parts:** Part is the parent, holding part number, stock, reorder level, price, datasheet and notes. Resistor, Capacitor and Semiconductor add resistance and tolerance, capacitance and voltage, and kind and package. Six parts that fit none (a trimmer, banana sockets, a Pico, solder, a button and a breadboard) stay on Part itself, which shows that items may sit on the parent.
- **Comic con:** Collectable is the parent, with size, condition, framed and notes. Poster, Photo print and Programme replace its `kind` choice and add printing, photographer and finish, and pages. Their covers keep the poster style.
- **Movies:** Memorabilia is the parent, with condition, price paid and notes. Poster keeps size and framed; Ticket stub adds a screening date and seat; Programme adds pages. A ticket stub and a programme were added so every subtype has an item, each connected to its film like the posters.
- **The `kind` choice goes** where a subtype says the same thing. A field that only one subtype used moves down to it, and the shared ones stay up.
- **Collections keep working** without change: "Running low", "Not signed yet" and "No poster yet" filter by the parent or by a field the parent has, which the family widening and the effective schema cover. The shipped smart-collection tests pass unchanged.
- **Installs made before this** keep their single types; only new installs get the subtypes. Nothing migrates, since a pack's types are the user's once added.

## What other tools do with a hierarchy of types, and what Menagerist chose (2026-11-26)

**Decision:** Parent types are one level deep, a subtype takes its parent's fields live, items may sit on the parent, and searching the parent includes its subtypes (#320, #773). This records what was compared. It was read from each project's public documentation on 2026-11-26; where a page said nothing, it says "not confirmed" instead of guessing, and it is a comparison of what was found, not a verdict on the tools.

| Tool        | What its documentation says                                                                                                                                                                          | Hierarchy of types or categories                         | Child takes its parent's fields                                                                  |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| Tana        | A supertag can extend another; the child gets the parent's template fields and content, can add its own, and cannot remove the inherited ones; fields added to the child do not appear on the parent | Yes                                                      | Yes                                                                                              |
| InvenTree   | Part categories are hierarchical, and a category's part list includes its sub-categories' parts; a template part has variants that reuse its information                                             | Yes, for categories and for template and variant parts   | Partly: a variant reuses its template's information, and the docs read did not list which fields |
| Koillection | A collection holds items and can hold nested collections; templates add fields to items                                                                                                              | Yes, for collections                                     | Not confirmed                                                                                    |
| Snipe-IT    | An asset has a category and a model; a model carries a custom fieldset, and assets inherit from it                                                                                                   | No parent categories mentioned                           | Not between types: a model passes fields to its assets                                           |
| Binner      | The README lists nested category placement and custom fields                                                                                                                                         | Appears so, with no detail given                         | Not confirmed                                                                                    |
| Homebox     | The README lists categories, locations, tags and custom fields on items                                                                                                                              | Not confirmed (the documentation site could not be read) | Not confirmed                                                                                    |

- **What matched our need.** Tana's extended supertags and InvenTree's template and variant parts are the closest to a base that several kinds share. Both keep the base's fields in one place, which is what a collector wants for Memorabilia with Poster, Photo print and Programme.
- **One level.** No collector case here needs a deeper tree, and each extra level makes inherited fields, the merge or keep choices, the family search and the grouped picker recursive (see "Parent types: an item type may be a subtype of another").
- **A live link, not a copy.** A subtype's fields come from the parent as they are now (see "A subtype uses its parent's fields: the effective schema"), so a field added to the parent appears on every subtype and an item's values are never rewritten.
- **Items on the parent.** An item may be of the parent type itself, as a loose ticket may be Memorabilia and no subtype. The tools above that say anything on this did not settle it for us, so this follows the collector case.
- **Refusals.** A parent with subtypes cannot be deleted, and a subtype and its parent cannot define the same field key, so one key always has one meaning.
- **Not compared:** how each tool searches a parent. Tana's documentation does not say whether a node tagged with a child appears in the parent's search; here a parent's search includes its subtypes (see "Searching by a parent type includes its subtypes").

## An untouched type editor does not ask to discard changes (2026-11-26)

**Decision:** Opening a type that has fields and pressing Cancel or Escape closes the editor without asking "Discard changes?", for item types and relationship types alike (#780).

- **Cause:** the editor shell compares what the form holds now with what it held when it opened. The schema editor rewrites the schema it is given as soon as it mounts (it adds the layout, version and highlights it keeps), so a stored schema written by a script or an older version was already different a moment after opening. A type with no fields never wrote anything back, so it did not show the problem.
- **Fix:** an edit loads the schema through `settleSchema` (`lib/schema-editor-items.ts`), the same conversion the schema editor applies, so the form holds the schema as the editor will write it from the start and opening it is not a change. The conversion is stable: settling a settled schema gives the same schema. Connection types pass the `connection` highlight list the editor is given there.
- **Why not take the baseline later:** the editor mounts when the dialog opens and writes in its own time, so any "wait until it has settled" would be a timing guess, and a real edit made quickly could be taken for the baseline. Starting from the settled schema needs no timing.
- **What does not change:** a type saved without touching the schema sends the settled schema, as it did before, since the editor wrote that back anyway. A real edit still asks.

## Searching the item types shows a family together (2026-11-26)

**Decision:** On the Item types page, a search that matches a parent type also lists its subtypes, and one that matches a subtype also lists its parent, so a subtype is never shown without its place in the family (#320, #791).

- **Matching** is as before: the words in a type's name or slug, ignoring case. The rule is `matchTypes` in `lib/type-names.ts`, which keeps the order it is given; the list then puts each subtype after its parent as it does without a search.
- **A parent that matches** brings all its subtypes. **A subtype that matches** brings its parent but not its siblings, since they did not match. A subtype whose parent is gone matches on its own.
- **Limit:** like the rest of this page's search, it works on the types loaded so far (50 at a time), so a family split across pages is complete only once both pages have loaded. Searching on the server across every page is #792, with the other lists' search.

## One convention for paging, sorting and searching every list (2026-11-26)

**Decision:** Every list route that pages takes `after`, `limit`, `sort` and `order`, and `q` where it has text to search. The rules are in [API_STYLE.md](API_STYLE.md#sort-order-and-search); this records the choices behind them (#619, #620).

- **Default order stays `id` ascending.** Changing it to newest first would reorder every list for clients that rely on it. `order=desc` with no `sort` gives newest first, since ids are uuid7.
- **No offsets, tables included.** A table pages with "next" and shows `Total-Count`. Offsets get slower with depth and skip or repeat rows when the list changes, and sort and search find a row faster than a page number.
- **`sort` is an enum per route, so an unknown key is a 422,** like any other enum parameter such as `kind`. The issue suggested a 400, but a 400 here would be the one enum that answers differently, and the generated client gains a typed `sort` for free. An unreadable cursor, or one from a different `sort` or `order`, is a 400.
- **Keys are response field names** (`name`, `created_at`, `updated_at` and each route's own), so a client sorts by what it sees. Custom fields stay in item search's query-body `sort`.
- **Ties break on `id` in the direction of `order`, and empty values sort last in both directions.** That keeps one comparison for the cursor to resume from, instead of one per direction.
- **`q` matches ignoring case and accents,** as collections and the main search do. The presets list still uses a plain case-insensitive match; it moves over when `q` is rolled out (#624).
- **The lint rule `menagerist-list-paging-parameters` warns** while a route that pages lacks `limit`, `sort` or `order`. Its baseline counts the 10 routes that do not yet have them; the roll-out (#622, #623) lowers it to zero, and it becomes an error then.

## How the list cursor and the shared keyset helpers work (2026-11-26)

**Decision:** The cursor carries the last row's sort value as well as its id; a repository returns a `Page` holding the rows and the next cursor; and the keyset logic lives in two twin helpers, `shared_kernel/paging.py` (in memory) and `platform/keyset.py` (SQL). Collections is the reference route (#621).

- **The cursor carries the value,** not just the id with a lookup of the row's current value, which the recently deleted lists did. A row that was deleted or edited between pages does not move or lose the position, and the page needs no second query. The cost is a longer cursor that is only good for the `sort` and `order` that made it.
- **The cursor holds lists** (`s`, `o`, `k`), one entry per key, so sorting by several keys (#799) does not change its format.
- **Not signed:** it conveys no authority, since the scope filter applies to every page. Values are type-checked against the key before they reach the database, so a forged cursor is a 400, not a 500.
- **A bare id stays a valid cursor** for the default order. The frontend still pages collections by passing the last row's id, and links made before sorting existed keep working.
- **Text keys sort by `lower(column)`, and the cursor value is read from the database,** as an extra column of the same query, not recomputed in Python. Python and PostgreSQL disagree on lower-casing some characters, and a cursor that differs from what the next comparison sees would repeat or skip a row. The in-memory twin lower-cases in Python, so the two can differ on such characters, but each is consistent with itself.
- **The repository returns the next cursor,** from a `limit + 1` fetch inside the helper, so a router no longer fetches one extra row and builds the `Link` itself. The router sets `Link` from `result.next`.
- **A list filtered after paging** (collections holding an item) fetches only as many rows as the page still needs, so the last batch's cursor is the cursor of the last row kept, and it checks that a later row passes the filter before giving a `next`, so the last page never points to an empty one.
- **Empty values sort last in both directions,** with a single keyset condition per key: `(v > k) OR v IS NULL` ascending, `(v < k) OR v IS NULL` descending, and `v IS NULL` with the id after it inside the empty tail.
- **Mixed-direction sorts** are not indexed. Single-key sorts on large lists may want an index on the key and id; add one when a list needs it.

## The recently deleted lists page by position, and an item's contents stay by id (2026-11-26)

**Decision:** The recently deleted lists (`/nodes/deleted`, `/collections/deleted`) take `sort` (`deleted_at` or `name`) and `order` like every other list, defaulting to `deleted_at` with `order=desc`. An item's contents (`/nodes/{id}/contents`) takes neither, and stays paged by the id of the last item (#622).

- **A cursor is a position, not a row.** The old deleted lists found where to resume by reading the cursor row's `deleted_at`, so a cursor whose row had been restored or purged gave an empty page. The shared cursor holds the value, so the next page continues past where the row was. The app follows the `Link` header's cursor (`nextCursor` in `recently-deleted.ts`) instead of sending the last row's id.
- **The default is a sort, not no sort.** With no `sort` the list asks the repository for `deleted_at`, and the route's `order` defaults to `desc`, so a request with no parameters still lists the newest deletion first. `DeletedPageParams` carries that default.
- **The contents cannot sort.** Items come from walking connections in (depth, id) order, in memory, not from a query that could order by a column. A positional id cursor is the honest cursor for that, so the paging lint rule skips the route.

## The items list sorts through the shared cursor, and a smart collection through the search engine (2026-11-26)

**Decision:** `GET /nodes` takes `sort` (`name`, `type`, `created_at`, `updated_at`) and `order` through the shared keyset helper. A smart collection's list keeps going through the search engine, which orders by `name`, `created_at` or `updated_at`, and the route turns between the two cursors at the edge (#622).

- **A new `page` on the repository, `list` unchanged.** Five internal callers (the collection bridge, the transfer targets, query preparation, the unused-type check and item reach) walk every item by id through `list`. They keep that; only the API takes the new method.
- **The item name sorts ignoring case and accents,** as the search sort does, so a list and a search of the same items agree. The type sorts ignoring case, and an item without a type goes last in either direction.
- **The two cursors stay separate.** The search engine's cursor is its sort values and an id, and the shared one is the same plus the sort and direction. The smart path checks the sort and direction against the request, checks that each value is the kind the sort compares with, and rebuilds the engine's cursor from the values. A forged one is a 400.
- **A smart collection cannot sort by type,** because the engine has no such key, and it needs a `sort` to go with `order=desc`, because the engine's id tiebreak always ascends. Both are a 400 that says so. Sorting by custom fields stays in item search's query-body `sort`.
- **No list returns more than 100 rows a page.** The few end-to-end specs and app screens that asked for 200 or 500 now follow `Link` (`listAll` in the specs, `fetchItems` and `fetchAllNodeTypes` in the app).
- **The paging lint rule is an error.** The baseline is empty; the one exemption is an item's contents, which come in (depth, id) order.

## The lists a person or an instance holds in small numbers page in memory, in the use case (2026-11-26)

**Decision:** The API tokens, devices, sessions (yours and everyone's), accounts, personal exports, uploaded import files, backups and a job's runs take `sort`, `order`, `after` and `limit`, and send `Link` and `Total-Count`, like the lists that come from a table. Their use cases return a `Page`, built by `page_rows` over the rows they already read (#623).

- **In the use case, like every other list.** A route only turns the query parameters into a query and the `Page` into headers and a body. The query is a `PagedQuery` and the result a `Page`, the same as collections or items, so a list does not behave differently because of where its rows come from.
- **In memory, not in a query.** These rows come from a file store (backups, exports), from a person's own few rows (tokens, devices, sessions), from an administrator's small account list, or from a history that is kept to a bound (job runs). Reading them is the cost, and a keyset query would not make it cheaper. `page_rows` is the function the in-memory repositories use, so the order, the empty-values-last rule and the cursor match everywhere. A `Page` made this way carries `total`, the rows read.
- **The command line asks for every row.** `backup list` and `identity list` pass `limit=MAX_PAGE_ROWS`, and the user search source does the same, so each still sees every account or archive.
- **The defaults are the old orders.** Newest first for tokens, sessions, exports, imports, backups and runs (`NewestFirstPageParams`, with the creation time as the default sort); most recently used first for devices; by username for accounts.
- **Breaking:** these lists no longer return everything. A call with no `limit` now gets the first 50, and the app reads every page through `readPages` where it shows the whole list. A job's runs took `limit` (1 to 100, default 20) for "how many recent runs"; the standard `limit` replaces it, and a page can reach back through up to 1,000 runs.
- **Left as they are:** the registries (catalogue, example packs, settings, scheduled jobs, device name suggestions) and answers that are computed rather than listed (an item's path, the count by type, the shared subtype fields, an item's media, attribute values, item fields).

## Every list with text takes `q`, and it reads what a person sees (2026-11-26)

**Decision:** Each list that has text to search takes `q`, a case- and accent-insensitive contains filter of at most 200 characters, through the same query parameter the collections, presets and items lists already had. A new `SearchedPagedQuery` carries it, so the use case passes it down and the in-memory and SQL lists read it the same way. Closes #624 and the gap in #792.

- **One helper per side.** `contains_any` (`platform/text_search.py`) ORs `unaccent(column) ILIKE` over the columns a list names, with `%`, `_` and `` escaped; `matches_text` (`shared_kernel/text.py`) is the in-memory twin, built on the same `fold` the main search uses. A blank `q` adds no condition.
- **The fields are the ones a person sees.** Types read label, slug and description (connection types add the reverse label), connections the type, the recently deleted lists the name (items add the type), and the small lists what names them: a token's name, a device's name and platform, an account's username, display name and role, a backup's label and app version, an uploaded file's name.
- **A person's own devices and sessions do not match the IP address or browser string.** An administrator listing everyone's sessions does, because that is how they find which session is from where. The personal lists would only make a person search for the address they are already on.
- **A connection is found by its type, not by the names of the items it joins.** Those names belong to other rows, and a join to them would make the filter slower than the list it filters; the main search already finds items by name.
- **No `q` on personal exports or a job's runs.** Their only text is a generated name or a fixed job label, so a filter would find nothing a sort does not.

## A list sorts by up to three keys, each with its own direction, as repeated parameters (2026-11-26)

**Decision:** `sort` and `order` on every paged list are repeatable and pair by position: `sort=name&sort=updated_at&order=asc&order=desc` orders by name ascending, then by last update descending, and the id follows the last key. A lone `?sort=name&order=desc` is the same request as before. At most three keys, no key twice, and no more directions than keys, or the request is a 422. Closes #799.

- **Repeated parameters, not a `-name,updated_at` string.** The issue sketched a comma list with a `-` prefix. That would make `sort` a string in the schema, so the generated client could no longer check a key against the route's enum, the sort-key test would have needed a new place to read the allowed keys from, and a request mixing `order` with prefixes would have needed its own error. Repeating the parameters keeps the enum, needs no parsing, reads the same as the single-key form, and FastAPI and the generated client already speak it.
- **The first key stays `sort` and `order`.** `PageRequest` and `PagedQuery` keep those two fields as the first key and its direction, and add `then_by` for the rest, so the single-key lists, their use cases and their tests did not change. `PageParams` hands a route `first_sort`, `first_order` and `then_by`.
- **The cursor format did not change.** It already held a list of keys, directions and values. The keyset condition is the same chain it was, with each key's own direction in its comparison and the id in the last key's direction; empty values still sort last in both directions, per key.
- **A smart collection takes one key.** Its list goes through the search engine, which has its own cursor and a fixed id tiebreak, so a second key is a 400 rather than a quietly different order.
- **No index was added for them.** A sort whose directions differ cannot use a plain index, and a sort of several keys is not promised to be fast on a large list such as the items. The first list that needs one should bring an index for the sort it is meant to serve.
- **Breaking:** the schema type of `sort` and `order` changes from one enum value to an array of them, which a typed client sees as a change of type. On the wire, a single `sort=name&order=desc` works unchanged.

## One paged-list controller, in two modes: scroll for the main list, pages for tables and shared screens (2026-11-26)

**Decision:** Every list the app reads a page at a time uses `PagedList` (`frontend/src/lib/paged-list.svelte.ts`), in `append` mode for an infinite list (with `ListFoot`) or `page` mode for a table or one of several lists on a screen (with `PageNav`). Part of #611, and the base for #610, #592 and #792.

- **A class with no effects, not a component or plain functions.** About a dozen pages each carried their own `fetchPage`: a sequence number, a `loadFailed` and a `pageFailed` flag, a `/rel="next"/` regex and a reset when the search changed. A component to wrap the list would have fought the pages that differ (bulk selection, parents grouped with their subtypes, the smart-collection split). Plain functions would have left the state, which is the part that was copied. A class keeps the state in one place and has no `$effect`, which Vitest does not run, so it is tested with a fake fetch and no component.
- **The server's cursor, not the last row's id.** Pages asked for the next page with `rows.at(-1)?.id`, which the API accepts only for the default order. With a sort the cursor is opaque and comes in the `Link` header, so the list reads it there. This is the reason to move every list before a sort control is added to any of them.
- **Scrolling or paging is by what the list is, not by its size.** The main list of a page scrolls (design §19). A table, a group of cards, or a screen with several lists pages. Three scrolling lists on one screen, as on Saved fields, would each load pages as the person moved past another, and a table has no end to scroll to.
- **Previous needs no server support.** The list keeps the cursor each page was read with, so Previous reads that page again. A page that changed meanwhile shows its new rows. There is no jump to a page number or the last page, for the reason the API has no offsets (see the list convention decision).
- **After a change the list reads the page again.** `refresh()` keeps the rows shown until the new ones arrive, and falls back to the page before when the page has emptied. Creating a row calls `load()`, which goes to the first page, where the newest comes first.
- **Reading everything stays.** `readPages` is for the pickers and loaders that need every row; a list a person looks at uses `PagedList`.

## The SQL-paged library lists send `Total-Count` too (2026-11-27)

**Decision:** Saved fields, item types and their subtypes, connection types, connections, collections and the two recently deleted lists send `Total-Count`, the number of rows that match the filters, on every page. `keyset_page` takes `with_total` and counts the same rows without the cursor condition. Part of #611, so a table can say "11–20 of 23" and a heading can show a real count.

- **The convention already said so.** `API_STYLE.md` has `Total-Count` as the number of items matching the filters, and tables page with "next" and show it. The lists that page in memory sent it (their `Page` carries the total), the SQL ones did not, so the app could not show a range for them.
- **One extra query, scoped like the page.** The count runs over the statement the repository hands the helper: the owner's scope and the route's filters, before the cursor condition, so every page of a list reports the same number and `q` narrows it. It is opt-in, not the default, because a count has a price on a large table.
- **Not for the items list.** Items count to a cap (1,000 for a text search) and say so in `Total-Count-Capped`, which is its own decision above, and the contents of an item are walked in memory. A list of collections filtered by `item_id` is filtered after the rows are read, so it has no total.
- **The deleted lists count inside the page.** They counted all deleted rows in a second query that ignored `q`, so after `q` was added `Total-Count` no longer followed the filter. They now return the `Page` with its own total, and the result types that only carried the count are gone.
- **Not breaking:** a new response header on six more routes, documented in the schema.

## Tables sort on the server, from the column header (2026-11-27)

**Decision:** A sortable column header in `DataTable` is a button that asks the list route for that order (`sort` and `order`), for every table, whether it pages or reads every row. Ascending, then descending, then the server's own order. Part of #610.

- **The server, not the browser.** #610 suggested sorting in the browser where the whole list is loaded and on the server where it is not. A table that pages (the tokens, ten to a page) can only be sorted by the server, because a browser sort would reorder the page on screen and nothing else. The small tables that read every row could sort locally, but then each table would carry a comparison of names, dates and empty values that has to agree with the server's order for ties, and two code paths would do one job. One path costs a request per click on lists that are small.
- **The route's own enum is the allow-list.** `sortKey` is typed against the generated sort enum of each list (`ApiTokenSort`, `UserSort`, `BackupSort`), so a column the route cannot sort by does not compile.
- **A new sort starts from the first page.** A paged table reloads from its first page whenever the order changes, since the cursor only resumes the sort that made it.
- **The default is the server's order,** shown with no arrow and `aria-sort="none"`, as the issue proposed; the sort is held in the page, not saved.
- **Phones.** The tables show only on wide screens, so there is no header to click on a phone. A sort control for the cards can follow.

## The Item types search asks the server, and adds each match's family from every type (2026-11-27)

**Decision:** The Item types page passes what was typed to the list route as `q` (after a 300 ms pause) and pages through the matches. Each match is shown with its family: a parent brings its subtypes and a subtype brings its parent. The families come from the complete set of types the page already loads for its "Subtype of" choices, not from the pages read so far. Part of #792.

- **The search no longer stops at what has scrolled in.** It matched over the rows loaded so far (50 at a time), so a type further down could not be found, and a parent and its subtypes on different pages showed the family split until the other page loaded. The server matches the label, slug and description, ignoring case and accents, like the other searches.
- **Matching on the server, families from the complete set.** The server's `q` answers "which types match" and nothing about families. Adding a family flag to the route would have been a second query shape for one page; the page already holds every type (it needs them for the parent choices), so `withFamilies` adds the parent and subtypes from that set. The matches are shown as they are until the set has loaded.
- **The page around the search had assumed the loaded rows were the whole list.** The search box hid itself once a search narrowed the rows below eight, "No item types yet" showed for a search with no matches, a subtype's count and colours were worked out from the loaded rows, and the foot counted the matches only. The box now stays while there is a search or more pages, the empty states tell a search with no matches from a library with no types, and the family is looked up in the complete set.
- **Other lists.** Collections, Items, a collection's items and the add-items dialog already ask the server for `q`.

## The Items sort control writes the filter's sort, and the default order is unchanged (2026-11-27)

**Decision:** The Items toolbar has a "Sort by" select with Oldest first, Newest first, Recently updated, Name A to Z and Name Z to A. It reads and writes the `sort` that the Filters dialog edits, which lives in the address (`?f=`), so a link, a reload and Back keep the order. A sort that is none of the five shows as "Custom sort". Part of #592.

- **One sort, two ways to set it.** The control does not keep a sort of its own. It is a set of presets over `Query.sort`, so the toolbar and the dialog cannot disagree, and a custom sort built in the dialog (two keys, or a field) shows as custom rather than as a wrong choice. "Custom sort" is shown but not chosen from the select; it is changed in Filters.
- **Oldest first is no sort.** The plain list comes in creation order (by id), so that is what it is called, and choosing it clears the sort and returns to the plain list, which is the faster path. Any other choice moves the page to the search endpoint, which already pages by cursor.
- **The default is not changed.** #592 suggests newest first as the default, since "by id" is not an order people recognise. That changes what everyone sees when they open Items, and moves the default list onto the search endpoint, so it is left for a decision of its own. The control makes the order visible and one choice away.
- **The toolbar wraps on a phone.** The row of controls did not wrap, so the select was squeezed to two letters at 360 px; the row now wraps and the select keeps its size.
- **Not done:** the same control on a collection's page and the Collections list, which #592 asks for once the Items one is settled.

## A list keeps its rows while it reloads, and one table component owns every list state (2026-11-27)

**Decision:** A table or list that is sorted, searched or filtered again keeps its rows on screen, dimmed, until the new first page arrives, instead of emptying and showing a skeleton. `PagedList.load` takes `keepRows`, `DataTable` takes `busy`, and `ListTable` (`components/list-table.svelte`) is the one component that decides what a list shows: a skeleton on the first load only (after 300ms), a failure with Try again, the empty message once a read has finished with nothing, and otherwise the rows, as a table from `md` up and as cards below. All eight tables that used `DataTable` for a list use it.

- **Why.** Emptying on every reload collapsed the table and the page below it moved, and each page had its own branch tying the skeleton to `loading`, `loadingDisplay.show` or the row count, so the wrong one was easy to write. The rule is now in one function, `listTableState`, which is unit tested.
- **Effects must not read what they set.** Pages call `load` from an `$effect`. The first version read the row count to decide whether to keep rows, so the effect depended on the rows it set, re-ran and never settled; the count is read untracked. Effects do not run under Vitest, so only an e2e spec catches this class of bug.
- **The failure is the standard one.** Where a page showed its own alert with a Retry button, it now shows `LoadFailed`, which is offline-aware. Recently deleted lost the server's error text for the same reason.
- **A card list sorts by a select.** The Collections list has "Sort by" with the Items page's names (`lib/list-sort-choices.ts`), kept in the address as `?sort=`. The route's own order is the first choice.
- **Not done:** the Items list and a collection's items still keep their own paging state (they read the server's cursor, not the last row's id); the collection page has no sort control yet.

## The main search asks the list routes for their matches (2026-11-27)

**Decision:** The item type, saved field and account sources of `GET /search` pass the text to their list use case as `q` and read every match, instead of reading the whole list and filtering in the bridge. Items and collections already did. The search is no narrower than before for any of them.

- **Every match, not the first few.** The search ranks hits itself and the best one may come last in id order, so a source still reads all the matches a page at a time (up to 10,000), now with the database doing the filtering.
- **`q` is as wide as the search was.** Saved fields matched label and description in the bridge but `q` matched the label only, so the list's `q` now covers the description too (the same `contains_any` as item types), in SQL and in memory. Item types gain the description in the search, and accounts gain the role, because the lists' `q` already reads them.
- **Not changed:** example packs, settings, preferences and scheduled tasks are not paged lists, so they keep their own matching.

## A collection's page sorts its items for the view only (2026-11-27)

**Decision:** The collection page has a "Sort by" select with the Items page's five orders, kept in the address as `?sort=`. On a manual collection it sorts the items through the item list route. On a smart collection it replaces the saved order in the search it sends, and "As saved" (the default, no `?sort=`) keeps the collection's own. The choice is never written to the collection: saving a different order would be a change to the collection's definition, made through Edit conditions, not by looking at it.

- **Why view only.** A smart collection is a saved search with a saved sort. Someone who only wants the newest first for a minute should not rewrite a collection that other pages (Home, the item page) read in its own order. The same applies to a collection someone else can see, and it keeps the page's behaviour the same for manual and smart.
- **Oldest first on a smart collection is an order, not the default.** It sends an empty sort, so a collection saved newest first can be looked at in creation order; "As saved" is the way back.
- **Removing an item and undoing it** puts the row back in id order by hand. In any other order there is no place to put it, so the list is read again.

## The scheduled tasks list pages, sorts and searches on the server (2026-11-27)

**Decision:** `GET /scheduling/jobs` takes `after`, `limit`, `sort`, `order` and `q` like every other list, and sends `Link` and `Total-Count`. It sorts by `title`, `next_run_at` and `last_run`, with a task that has no next run or has never run last in either direction, and by title when no sort is given. `q` matches the title and the description, ignoring case and accents, and the global search's scheduled task source now asks for it instead of filtering in the bridge.

- **Why a registry list is paged at all.** The route returns about twenty rows, and a browser-side sort would have done. But "every table sorts on the server" is the rule a page can rely on (`ListTable`, the sortable headers, the API lint), a second rule for the few small lists is one more thing to remember, and it gives the search `q` for free. The page reads every page, since it scrolls to a task and follows the progress of the active ones.
- **In memory, not in a query.** The jobs come from the registry and each needs its schedule, next run and last run read, so the list is built whole and then ordered, searched and paged with `page_rows`, the way a person's own few rows are. A job has a key, not an id, so the cursor ties on a UUID derived from the key.
- **The default order changes.** It was the order jobs were registered in; it is now by title, which does not move when a module adds a job.

## The Items list reads through PagedList, and infinite scroll loads two and a half screens ahead (2026-11-27)

**Decision:** The Items page keeps no paging state of its own. A `PagedList` owns its rows, the cursor, whether there is more, the count and the first-page and later-page failures, and a small reader (`readItems`) wraps `loadItemsPage`, which reads the plain list or, with a filter or a sort, the search. A page result may now carry its own `cursor` and `total`, since the search gives them in the body, not in headers, and the list says when the read in flight is a further page (`loadingMore`). The infinite list foot starts the next page two and a half screens before the end (it was one and a half).

- **What stays on the page.** The warning marks, the filter error, the "too many conditions" notice, the capped-count flag and the exact-count tracker that upgrades "1,000+" are set by the reader, and only for the newest read, so a slow answer to an old search cannot change them.
- **Why two and a half.** At one and a half a quick scroll or a slow connection still caught the spinner. More than about three screens would load a second page on the first scroll that nobody reads.
- **Not done:** a collection's items still keep their own paging state, because a collection page has a manual path (the item list route) and a smart path (the search) and the saved-order rules of #835.

## A collection's items read through PagedList, with one reader for both kinds (2026-11-27)

**Decision:** The collection page keeps no paging state of its own. A `PagedList` owns the rows, the cursor, whether there is more, and the first-page and later-page failures, and one reader (`readItems`) runs the item list route for a manual collection and the search for a smart one, with the order for the view (`?sort=`), the box, the type and the page's own narrowing as its parameters. That was the last page paging by hand, so the guard test's list of them is empty.

- **`clear()` for another collection.** Opening a different collection must not leave the old one's items on screen while the new ones are found, and a read still in flight for the old one must not land. `PagedList.clear()` empties the list, forgets any failure and drops a read in flight, without reading anything; `load` with `keepRows` is for the same collection read again.
- **What the reader sets.** A smart collection's warnings, its "too large" flag, the capped count and the filter error are set by the reader, and only for the newest read. A manual collection's 404 sets `notFound` there too.
- **Same behaviour.** Removing an item and undoing it still edit the rows by hand, in creation order only (any other order reads the list again); a reload keeps the old rows, dimmed, until the new first page arrives; a failed later page keeps its rows with Try again.

## The item page names its connections by id, not from the first 500 items (2026-11-28)

The item page read up to 500 items on every load only to name the item on the other end of each connection (#792). A connection to an item past the first 500 showed "View item" with no name or summary, and was never checked against the connection type's limits.

- **`GET /nodes` takes a repeated `id`.** Up to 100 ids, each once; it lists those items among the ones you can see, so an id that is not one is left out, and `Total-Count` counts what was found. It narrows a manual collection's items too, and is refused for a smart collection, which already chooses its items by its search. It is additive, so not a breaking change.
- **The page reads the other ends of its connections.** `fetchItemsById` asks for the distinct ids, 100 to a request, and keeps what it got when a request fails, so names still show. Connections made on the page add their targets, which the search already returned.

## Aggregates are one endpoint over the search's condition tree (2026-11-28)

Totals on a collection page, a dashboard panel and a grouped total all need the same thing: a number taken over the items a query matches (#134, #135, #136). So there is one endpoint, `POST /nodes/aggregate`, and no collection-specific one: a collection's items are already a query, manual (a collection condition) or smart (its saved tree).

- **Measures name a field, not an expression.** A measure is a function over one item type's field (`type` and `key`) or every type field copied from a saved field (`origin`), so "my Value saved field across every type" is one measure. A `computed` source can join them when computed fields land without changing the endpoint. Fields of one item (`field_kind` on an item's own overlay) are left out for now: they have no schema to check a function against.
- **Money is added up per currency and never converted.** A money measure answers with one value for each currency found. The conversion rate is not ours to guess, and a single mixed total would be wrong whenever two currencies are present.
- **Exact sums.** SQL adds JSON numbers as `numeric` and rounds to six places, and the in-memory evaluator uses `Decimal`, so the two agree (a parity test runs both) and money does not drift.
- **The use case resolves, the repository evaluates.** `AggregateNodes` parses the query and measures, finds each measure's fields in the item types (a type's field is read from its subtypes too) and passes `ResolvedMeasure`s to `NodeRepository.aggregate`, one `SELECT` per measure.
- **Grouping:** see the entry below. **Not yet:** the totals on the collection page and Home (#136).

## Aggregate groups split the rows in the database, order and cut them in the use case (2026-11-28)

`group_by` on `POST /nodes/aggregate` (#135) splits the matching items by a field, the item type or a tag.

- **One row for each item and key.** Each grouping becomes a JSON array of the keys an item is in (`[null]` for none), expanded with `jsonb_array_elements_text` in a lateral `SELECT DISTINCT`, so an item that holds the same choice twice is in that group once. A measure is then its ordinary `SELECT` grouped by that key (and by currency for money), and the group's size is the same query with a count of items. The in-memory evaluator buckets the nodes by the same keys and reuses its own measure code, so the parity tests in `test_node_aggregate_groups.py` cover both.
- **Every group comes back, the use case orders and cuts.** `NodeRepository.aggregate_groups` returns all groups unordered, and `arrange_groups` (domain) sorts them and splits off those past the limit, so the ordering rules (unset last, empty values last, ties by key) are written once and tested without a database. Ordering in SQL would need a `LIMIT` per measure and a second pass for the remainder. The cost is that a field with many distinct values is read in full; a group is a key, a count and a few numbers, so it stays small.
- **`other` counts items once.** `aggregate_outside_groups` selects the items that are in any group not shown (an `IN` over their ids) and measures them as a whole, since a total of group totals would count an item in two hidden groups twice and cannot add averages or distinct counts at all.
- **Only kinds with a stable text key.** Text, choice, multiple-choice and yes/no fields can group; numbers, money and dates would need bucketing rules (ranges, a currency, a month) that are a product decision. A money measure cannot order the groups, as it has no single number.
- **Related items are the same shape.** `by: related` swaps the key array for a lateral `SELECT DISTINCT` over `edges` joined to the far item, with the live-edge, live-item and scope tests a `connection` condition applies, and an outer join so an item with no connection is in the unset group. The key is the far item's id and the label its name, read in the same query as the count (`min(name)`). The in-memory evaluator reads the same edge store through `connected`. A relationship with no direction is read from either end, as in a connection condition, and the relationship must be live, or the grouping warns and lists nothing.

## A collection stores its totals as an opaque list of measures (2026-11-28)

The totals above a collection's items (#136) are the person's own choice, so they are stored on the collection, not in a preference: a collection already belongs to one person, and the totals describe it.

- **`summary` is a nullable JSON list.** Null means automatic (the client picks totals from the item types in the collection); a list, even an empty one, is the person's own choice. `PATCH` sets it with `summary` and goes back to automatic with `reset_summary`, since omitting a field leaves it as it was and so null cannot mean reset.
- **Opaque to the collections module, as `definition` is.** The module checks only the shape (up to ten flat objects of short `fn`, `type`, `key` and `origin` text), so it need not import the graph module's measures. Whether an entry still names a real field, and a function that can read it, is `POST /nodes/aggregate`'s to say each time it runs, so a field removed later gives a warning rather than a stored lie.

## One rule for what a measure looks like (2026-11-28)

A measure (`{fn, type, key}`, `{fn, origin}`, or a bare `count`) is accepted in four places: the aggregate endpoint, a collection's `summary`, Home's totals and a bundle's collections. `shared_kernel/measure_shape.py` holds the shape rules once (the functions, the keys, a type's field needing both `type` and `key`, `origin` excluding them, short non-empty text without NUL), and each place calls it, so a total cannot be saved that the aggregate would refuse for its shape. It does not check that a field still exists or that a function can read its kind: fields change after a total is saved, so that stays with the aggregate, and the strip copes with a total that no longer runs (it reads each on its own when the batch is refused and marks only that one).

## Home's totals are a hidden per-person setting over every item (2026-11-28)

Home's Totals block (#136) uses the same strip as a collection page, with its totals kept in the hidden per-person setting `home.totals`, as `home.collections` keeps the collections.

- **A hidden setting may hold any JSON.** A shown tunable must stay flat (one scalar or a list of strings), because the Preferences form draws it. A hidden one is never drawn, so `_is_flat` is only checked for shown ones, `SettingValue` and the API's `SettingJson` widen to objects and lists of objects, and storage (JSONB) needed no change. A shown structured setting would still need a widget, so it stays refused.
- **An object, not a nullable list.** `home.totals` is `{automatic, measures}`: `automatic` (the default) lets the client pick, otherwise `measures` is the person's own list of `{fn, type, key, origin}` (ten at most, the same shape as a collection's `summary`), and an empty list is the choice of none. Null is avoided so "no value" and "chose nothing" cannot be confused in the settings layers. The server returns every measure key, null when unused, and the client drops them.
- **Over every item, for now.** The plan on #122 gave the block a query as well; nothing on Home chooses one yet, so the block totals every item, and the query can join the setting when something does.
- **Each collection on Home has its own strip (#874).** A collection chosen for Home shows the totals saved on it (`summary`), under its newest items, so a spend figure is never blended across films, books and coins. It is the collection page's strip, so it edits the same `summary`; the region is named "Totals for {collection}" to tell strips apart. The automatic totals need the item types in that collection, so each strip counts them with one request.

## A total can be split by item type or tag (2026-11-29)

A total kept on a collection (`summary`), on Home (`home.totals`) or in a bundle may say `by: "type"` or `by: "tag"` (#869). It still shows its one figure, with the figure for each group in a small list under it: the five largest groups, and the rest as "Other (n)".

- **`by` belongs to the kept total, not to the measure.** `POST /nodes/aggregate` groups the whole request one way, so `by` is refused there; `measure_shape_problem(..., kept=True)` is the one rule for the three kept places. The strip reads the unsplit figures in one request and each split in another, sending the server the measure without `by`.
- **The same figure split two ways is two totals.** `by` is part of a total's identity, so spend by type and spend by tag sit side by side; the same split twice is a repeat.
- **Type and tag only.** The aggregate can group by a field or a related item too, but those need a field or relationship chosen, so the Add dialog offers the two that need nothing more.
- **Counting items is a choice in the Add dialog.** "Number of items" is a total that reads no field (`{fn: count}`), listed after the fields so the menu still opens on one. It makes "how many of each type or tag" possible, but does not on its own make the strip appear: a collection with no totalisable fields still shows no strip until it has one, or a count is already saved.

## Home cards are a hidden per-person list of titled totals (2026-11-30)

A card on Home (#880) is a title, the items it looks at (every item, or one collection) and its own totals, each perhaps split by item type or tag. It is the general form of the Home totals block (#136) and the strip on a collection (#874): the same strip, over a query the person chose.

- **A hidden setting, `home.cards`.** A list of up to six `{id, title, collection, measures}`, like `home.totals` and `home.collections`: a card is the person's own layout, so it follows them to every device and is not listed in Preferences. Each card has its own id, so one can be renamed or removed without relying on its place in the list; `measures` use the same shape and limits as Home's totals (ten, none repeated).
- **A card has no automatic totals.** It starts empty and the person adds what they want, including "Number of items" for a split count, so the strip's "Use automatic totals" is not offered on a card.
- **What a card looks at is a collection or everything, for now.** The aggregate endpoint takes any query, but a filter builder on Home is a bigger design. A collection (manual or smart) already stands for a saved filter, so a card over a collection covers the common case. A card whose collection has gone says so and can be edited to look at another, and comes back if the collection is restored.
- **Removing a card offers Undo**, as it keeps a person's own work (its totals) that a collection on Home does not.

## "Every collection" is one subquery, not a lookup per collection (2026-11-30)

"In a collection" and "in no collection" name no list (#750), and the server used to list the caller's collection ids, look each up and put them all in an `IN` list (#757). Measured on Postgres, that was linear: with 1,000 collections preparing the query took about 0.9 seconds and ran 1,014 statements, and with 3,000 about 3.8 seconds and 3,034, with a 44 kB statement. Home's "Not in any collection" count takes the same path.

- **One target for every manual collection.** `EveryManualTarget` stands for all of the caller's live manual collections. SQL compiles it as one `EXISTS` over memberships, owner-scoped, with no id list (`collection_predicate(None, scope)`); the in-memory evaluator tests the same. Nothing is looked up per manual collection, so preparing the query takes about 14 ms and 6 statements at 3,000 collections.
- **Smart collections are read once.** `CollectionDefinitions.list_smart` returns only the caller's smart collections, a page at a time, and each is inlined as before, counted against `MAX_EXPANSIONS`. `list_ids`, which listed every collection, is gone.
- **Same answers, with one difference.** A collection named on its own (`in: [id]`) still goes through `get` and a `ManualTarget`. Nested too deeply, "every collection" now gives one warning rather than one per collection, and the manual collections no longer need to be stale at that depth.
- **The cost is tested in statements, not seconds.** `test_node_search_every_scale.py` compares 3 collections with 300 and checks the statement count and size stay flat, so it does not depend on the machine.

## Enrichment providers sit behind a port, each off until its own switch is on (2026-11-30)

Filling in an item from an outside source (#356) needs a foundation every provider plugs into (#357). The first piece is the `enrichment` module: no provider yet, so nothing calls out.

- **A port and a registry.** `EnrichmentProvider` has `info` (key, label, the kinds of record it searches such as `movie` or `person`, and whether it needs a key), `search` and `fetch`. `ProviderRegistry` holds the providers by key, refuses a repeat, and hands one out only through `enabled` or `require_enabled`, so a provider that is off is never asked anything. Each real provider takes an `OutboundHttp` (internal addresses refused, timeouts and size caps) and never builds an HTTP client; the existing architecture test already enforces that.
- **One settings group per provider, flat, no nested delimiter.** A provider's key `tmdb` names the group `enrichment_tmdb`, so its variables are `MENAGERIST_ENRICHMENT_TMDB_ENABLED` and, if it needs one, `MENAGERIST_ENRICHMENT_TMDB_API_KEY`. `EnrichmentProviderSettings` gives every provider the shared `enabled` switch (an admin setting, false by default); a subclass adds only what that source needs. `env_nested_delimiter` is not used: the whole settings layer (the generated reference, the `.env.example` round trip, setting keys, Docker secrets file names, the admin form, which draws flat scalars) assumes flat variables, and changing that for one feature was not worth it.
- **Keys are deployment-only secrets.** An API key is a `SecretStr` field with no `Tunable`, so it comes from the environment or a Docker secret, never the database, a backup or the API. The API says only `needs_api_key`. Each key is added with its provider's issue (#366 for TMDB), since a key field with no provider would be a variable that does nothing.
- **A provider cannot be added without its group.** `tests/architecture/test_enrichment_provider_groups.py` fails a registered provider with no `enrichment_<key>` group, or one that is not off by default. The registry refuses a key that is not lower snake case, since it becomes a variable name.
- **Access.** `GET /api/v1/enrichment/providers` lists what is on, gated by `enrichment:provider:read`, which every signed-in member holds. Only administrators change the switches, through the settings pages. Provenance is a value for now (provider, external id, fetched at); storing it on items is #360.

## Open Library is the first enrichment source (2026-11-30)

The first real provider on the port (#365, replacing #244): books, found by ISBN, title or author. It needs no key and is off until `enrichment_open_library.enabled` is turned on.

- **The external id is an edition id** (`OL7353617M`). An edition carries the publisher, page count and ISBNs that a work does not, and the id is what a later fetch and a stored match (#360) need.
- **Documented, current endpoints only.** Open Library's developer page calls its Search API "preferred" and its Books API (`/api/books?bibkeys=`) "legacy... may be phased out", so neither a one-request lookup nor `/search/editions.json` is used. One works search (`/search.json`) serves an ISBN (`q=isbn:<digits>`, after a check-digit test) and text alike. Asking for `editions` returns Open Library's own best-matching edition under each work (it prefers the query, the person's language, a readable book and a cover), so the provider does not guess one from `edition_key`.
- **A fetch is two requests.** The edition record (`/books/{id}.json`) has the page count, publishers, ISBNs and covers but names its authors only by key, and its search index has no page count or subjects; a work search keyed on the edition (`q=edition_key:{id}`) returns author names and subjects in one request, where the edition's own author keys would need one request each. If either fails the whole fetch fails: a record is never returned half filled. A merged edition (`/type/redirect`) is followed once, a deleted one is not found, and a second redirect is refused.
- **Open Library's own field names** (`title`, `authors`, `publishers`, `publish_year`, `page_count`, `subjects`, `isbn_13`, `isbn_10`, `cover_url`, `url`, ...); missing data is an empty list or `None`. Mapping them onto an item type's fields is #358's job. The schema is not guaranteed stable, so parsing ignores unknown fields, tolerates missing ones, and reads a key with or without its `/works/` or `/books/` prefix.
- **Covers are recorded, not fetched.** `cover_url` uses the cover id, which is not rate limited (an ISBN-addressed cover is limited to 100 requests per IP per five minutes). Whether #364 stores a copy or links to Open Library is decided there, as cover art can carry its publisher's rights.
- **Network discipline.** The shared client is the only HTTP client; the address is never admin configured; the reply is capped at 1 MiB; the reply must come from `openlibrary.org` after redirects; a timeout, a 429, a 5xx, an unreadable body or another host is one calm `ProviderUnavailableError`, and the query text is never logged.
- **Rate limits and bulk use.** Identified requests (a User-Agent with a contact address, `MENAGERIST_HTTP_CONTACT`) get three a second, others one. A search is one request and a fetch is two (three after a merged edition is followed). Bulk enrichment (#362) must not use this provider before the throttle and cache (#361) exist.
- **No language is sent** (`lang`) until the port carries one; a second book source (UPC, regional coverage) is tracked on #896.

## IGDB shows its logo too (2026-12-14)

**Decision:** `credit-logos/igdb.png` is the image igdb.com itself serves as "IGDB logo" (`android-chrome-512x512.png`), unaltered. It only names the source.

**Tradeoffs:** no brand page or licence for the logo was found. IGDB asks to be credited where users can see it, which the text credit does with or without the image, and deleting the file removes the logo.

## IGDB covers may be saved (2026-12-14)

**Decision:** IGDB declares `pictures_saveable`, so a game's cover can be kept as the item's own media, fetched at `t_1080p`.

**Why:** IGDB's FAQ answers "Am I allowed to store/cache the data locally?" with "Yes. In fact, we prefer if you store and serve the data to your end users."

**Tradeoffs:** the FAQ speaks of the data, not of covers by name, and the artwork is its publishers'. A saved copy stays if the source is turned off, and IGDB is then still credited, as for any source.

## IGDB's platforms and companies are records, with their logos (2026-12-14)

**Decision:** IGDB searches platforms and companies as well as games, each with its logo as its picture (`t_logo_med`, `t_1080p` when saved, PNG). A game's page lists its platforms and who made it. Age ratings are taken from PEGI and ESRB only.

**Tradeoffs:** a logo is its owner's trademark, used here only to identify the platform or company it stands for. Companies are matched by name, since IGDB's search does not cover them. Release dates by region and regional box art are not read: an item has nowhere to say which region it is.

## Example packs name their types' sources (2026-12-14)

**Decision:** a pack may list the source, kind and field mapping for its item types. Installing gives them to the types it creates or takes back that have none, through enrichment's own use case. The source stays off until an administrator turns it on.

**Why:** a type from a pack can be enriched without setting up its source by hand.

**Tradeoffs:** a source this server lacks, or one that cannot be set, is skipped without failing the install. Removal needs nothing: purging a type purges its sources, and a type kept because it was changed keeps them.

## An upgrade forgets saved lookups, unless a source says to keep them (2026-12-14)

**Decision:** the app's version is part of a cached lookup's key. Each source has "Forget lookups after an upgrade" (on by default); off, its lookups outlast the upgrade until they expire.

**Why:** a release can change what a record holds (a cover, more episodes), and a remembered one hid that for up to a day.

**Tradeoffs:** the first repeat of a lookup after an upgrade asks the source again. A rebuild of uncommitted changes keeps the same version, so it still needs the clear button. `CACHE_VERSION` stays for a change to the stored shape itself.

## The outbound client also sends POST, for sources that only answer it (2026-12-14)

IGDB and Twitch's sign-in take only `POST` (#1404). Rather than a second HTTP client, `OutboundHttp` gained `post`, under the same address, size and time rules as `get`.

- **No redirect is followed.** A source's credentials are in the body and headers, so a redirect comes back as the reply and nothing is sent anywhere else.
- **Never for a change at the far end.** A request that could not connect may be tried again on another of the host's addresses, which is safe only for a question.
- **The token stays in memory.** IGDB's provider gets one with the owner's client ID and secret, keeps it in the process until shortly before it runs out, and replaces it once if refused. It is not stored, so each worker holds its own.

## Outbound callers read replies through one checked get (2026-11-30)

The four callers of `OutboundHttp` (GitHub releases, GHCR, the cat service and Open Library) each repeated the same steps: map a transport failure, check the reply came from the trusted host, classify the status and parse the JSON. `checked_get`, `json_object` and `json_array` (`shared_kernel/outbound_reply.py`) do them once, in that order, and raise one neutral `OutboundReplyError` carrying a `ReplyProblem`. Each caller maps the problem onto its own domain error, and the GitHub and GHCR callers share that mapping (`release_failures.py`).

- **The host check is optional.** GHCR serves blobs by redirecting to another host, so it passes no host; the others pass the one host they trust. The host is checked before the status, so another host's error page is never read as a status.
- **`also_return` keeps the special statuses in the caller.** GitHub's 403 with an exhausted rate limit, GHCR's 401 and 403 and Open Library's 404 on an edition come back as replies, not errors.
- **Logging stays in the caller.** The helper never logs, so no address or query can leak from it.
- **Behaviour did not change.** The callers' existing tests pass unedited.

## Short-lived values sit behind one port (2026-11-30)

Enrichment needs a reply cache and a per-provider throttle, the Status page needs the last outcome of each source, and the request limiter keeps its own in-process counts. They share one need: a value that expires by itself. `ShortLivedStore` is that port, in `shared_kernel`, with `get`, `put` (time to live), `hit` (an atomic count in a window), `delete` and `clear` (explicit invalidation of one entry or a namespace) and `sweep`. Callers invalidate mostly by key design (what a value depends on, and a version, go in the key); there are no prefix deletes or tags, which nothing needs and a Redis adapter would find hard.

- **One unlogged Postgres table.** It is correct across workers, skips the write-ahead log, and a crash only empties it. It is excluded from backups. The port has no SQL-shaped methods, so a Redis adapter could be added without changing a caller; none is planned.
- **Database clock.** Expiry is judged with `clock_timestamp()` so workers agree, and so a long transaction does not freeze it.
- **Own transaction per call.** A cache write or a count never rolls back with the request that made it.
- **Expired rows are swept as they are written** (on a `put`, and when a `hit` starts a window), with `sweep` for a scheduled job if one is ever wanted.
- **The request limiter counts through it (#933).** Its limit now holds across workers instead of being multiplied by them. A refused request is counted too, but the window is fixed at its first request, so waiting out `Retry-After` still works. If the store cannot be reached the count falls back to this process (per worker), so a limit still applies and a failing store never switches the limiter off. The enrichment cache and throttle are #361.

## Enrichment lookups are cached and throttled around the provider (2026-11-30)

Every source needs the same two things: not asking twice, and not asking too fast. `CachedProvider` wraps any `EnrichmentProvider` and adds both through the shared short-lived store (#932), so a provider knows nothing about them and a new source gets them by being registered.

- **Addressed by digest.** An entry's key is a SHA-256 of the question (version, operation, kind, normalised text, limit), so the person's search text is never a key. Only a source's own reply is stored, under `enrichment:<source key>`, never a failure. Bump `CACHE_VERSION` when a source's fields are mapped differently and old entries are simply never read.
- **Two settings per source,** `cache_hours` (default 24, `0` is off) and `lookups_per_second` (default 1), instance-wide and tunable. They count lookups, not requests: an Open Library fetch is up to three requests, so one lookup a second stays within its three a second for an identified client.
- **The rate is a fixed one-second window.** A lookup over the rate waits for the next window if that is within 1.5 seconds, once; otherwise it raises `ProviderBusyError`, a 429 with `Retry-After`, so a bulk run (#362) can pause instead of retrying blindly. A lookup answered from the cache costs the source nothing and does not count.
- **A store that cannot be reached does not stop a lookup.** The cache is skipped and the rate is kept in this process instead, as the request limiter does.
- **Not here.** Clearing a source's cache from the admin page is #938; remembering which record an item matched is #360.

## An item remembers its match in its own table, not in source links (2026-11-30)

Re-enriching an item from the record it was matched to needs a stored provider and external id. Four places were weighed: reuse `source_links` as it is, relax its index and add a role, give enrichment a sibling table, or keep it as an item attribute.

- **A sibling table, `enrichment_links`, owned by the enrichment module.** One row per owner, item and provider (unique), holding the record kind, the external id, a hash per field as last applied, and when it was fetched. A second, non-unique index on owner, provider and external id finds every item matched to a record.
- **Why not `source_links`.** An import key is unique per record; an enrichment link cannot be, because two copies of one book are two items matched to one record. It also has no lookup by item, which is the question enrichment asks. Relaxing it would put two rules in one table behind a role column.
- **Why not an item attribute.** It would be copied blindly by duplicate-item, which the issue says is wrong, there would be no index to find items by record, and it would fight the item type schema.
- **Travels with the person, not the instance backup rules.** Items keep their ids in a personal export, so links export and import with them (optional, so an older archive imports); a link to a soft-deleted item is left out so it cannot dangle. The table is kept in an instance backup. Duplicate-item does not copy a link, since it is keyed by item id.
- **The hashes are opaque here.** The three-way comparison (stored hash, current value, source value) is first needed by the review step (#359) and by #234, so the helpers move to the shared kernel when the second user arrives, not before.
- **Not built yet.** The use cases (link, re-enrich, unlink) and the API arrive with the Enrich button (#358), which defines the flows. Whether unlinking deletes the row or keeps it as "unlinked" is decided there.

## An item type remembers its sources in the enrichment module (2026-11-30)

Which outside sources enrich which item types (#358) is stored as `enrichment_type_sources`, one row per owner, type and provider, holding the kind of record to search and a field mapping. The graph module learns nothing about enrichment.

- **Keyed by the type id, not the slug.** Backup and import already check references by id, and a stored source follows the type through a rename. A deleted type leaves its rows behind until purged; the personal export leaves out the sources of a type it leaves out.
- **A subtype uses its parent's sources until it sets its own.** The same rule as colour and icon. A type with its own list never merges with the parent's, so a person always sees what a type does by reading one list.
- **A source that is off is kept.** Choosing one is allowed while an administrator has it off, the type editor shows it as off, and the item page shows no button for it. Turning the switch back on brings everything back. A source this server no longer has, or a kind the provider stopped searching, is skipped on read and refused on write.
- **The mapping is stored as an opaque object.** The provider's field name to a field key of the type, which may be empty. Checking that every target is a live field of the type (parent fields included) is all that is done here; proposing and editing the mapping is the review (#359).
- **Reads from the graph go through a port.** `ItemTypes` gives enrichment a type's id, parent and live field keys, and an item's type, and is bridged to the graph repositories in `entrypoints/api/shared/bridges/`, so the enrichment module imports nothing from graph.
- **Access.** `enrichment:source:read` and `enrichment:source:write`, both content permissions every member holds and a token may be granted.

## Matching an item to a record stores only the link (2026-11-30)

Searching, linking and unlinking (#358) sit between choosing a source for a type and applying values to an item (#359).

- **Linking fetches first and writes nothing to the item.** `LinkItem` fetches the record, so an id the source does not have is refused and a merged record is stored under the id it now has. The link is stored with no field hashes: those are written when values are applied, which is the review's job.
- **One link per item and source.** A second link is a conflict (409) until the first is unlinked. Two items may share a record.
- **Unlinking deletes the row.** There is no "unlinked" state: nothing needs the history yet, and it is easy to add later if the review wants to remember a rejected match. Repeating an unlink is not an error, and unlinking works while the source is turned off, so a person can always let go of a match.
- **Search is a `POST`.** It asks an outside service, which a `GET` must not do. Blank text is refused before any request, and long text is cut to 200 characters.
- **The kind comes from the type, not the caller.** The request names only the source; the kind of record is the one the item's type is set to use (its parent's when it has set none), so a search cannot ask for a kind the person never chose.

## The review is worked out and applied on the server (2026-11-30)

Reviewing what a source would change on an item (#359) is a preview and an apply, both on the server, so bulk runs (#362) and capture (#363) can reuse them and the browser is only the screen.

- **What a row says.** Each source field is shown with the value that would be written (converted for the target field's kind, so what is shown is what is stored), what the item holds, and a status from a three-way comparison against the digest kept when a value was last applied: `new` (the item has nothing there), `same`, `source_changed` (the source has a newer value and the item is as it was applied), `item_edited` (the person changed it) or `conflict` (both differ). With no earlier apply, a differing value is a conflict, so a person's own value is never overwritten by default. `new` and `source_changed` are ticked by default. New tags are added to the item's own and never replace them.
- **Digests, not values.** The link keeps a digest of each applied value, by source field, and only for the record it came from; reviewing another record starts with no history. The comparison and the digest live in the shared kernel, and the converters are a registry by field kind there, so the import and later kinds such as money use the same ones. Matching a source field name to an item field is one definition shared with the CSV import.
- **The item is written through the item update.** Enrichment reads and writes items through a port; the bridge calls the graph's own update, so the type's validation and the permission to change the item apply as they do anywhere. The update takes the version the review was made from and refuses it, in the same transaction, if the item has moved on. The version is a field of the apply request, not an `If-Match` header, so a stale one is a conflict with the item's current state (409, `StaleVersionError`), not a failed precondition: the API reserves 412 for `If-Match`.
- **Not one transaction.** The item and the link live in different modules and sessions, so the item is written first and the link and the remembered mapping after. If the second step fails the item is changed and the digests are as they were; a later review reads that as the person's own edit and offers nothing over it, which loses nothing. The design said one transaction; sharing a session across modules was not worth it for an alpha.
- **Where fields go is remembered per type.** What the person chose for each field, ticked or not, is saved on the source of the type that defines it (the parent's when the item's type inherits it), so the next review starts from it. A mapping may name the core fields (name, description, tags) as well as the type's own.
- **A source that allows no storage can be looked at but not applied.** `ProviderInfo` carries `storage_allowed` and an attribution line, both defaulted until #895 declares them per source.
- **A new error.** `StaleVersionError` is a `ConflictError`, so it answers 409.

## An apply can be undone for an hour, from what the server kept (2026-11-30)

**Superseded (2026-12-24):** the store, the `undo_id` and the undo route are gone; an apply is undone from the item's history instead, by the group it returns (see "An item's matches to sources are kept as history").

Applying a review gives back an `undo_id`. The values to put back are not sent to the browser: the server keeps them in the short-lived store for an hour (what the apply changed, the item's version it produced, and the link as it was), under an unguessable token.

- **It only works while nothing has changed.** The undo is refused (409) if the item is no longer at the version the apply produced, so it can never overwrite something the person did afterwards; it works once, for the person and the item it was made for, and an unknown, used or expired token is a 404 that says nothing about why.
- **What it puts back.** Only the fields the apply changed. Tags and details return whole, exactly as they were, rather than by taking away what was added. A description that was empty returns as the empty string, since the item update leaves a missing one unchanged. A match the apply created is removed; one it changed is put back with its digests; one the person removed in between is recreated as it was.
- **The remembered mapping stays.** Where fields were said to go is a preference for the type, not part of what was written, so undo leaves it.
- **A convenience, never a gate.** If the store is down or a record is too large for it, the apply still succeeds and simply has no `undo_id`.

## Purging an item or a type purges what enrichment kept for it (2026-11-30)

`enrichment_links` and `enrichment_type_sources` hold plain ids with no foreign key, as the module owns its tables and the graph owns items and types. Nothing removed them when an item or type was purged, so they piled up (#967).

- **Through the same ports as the other dependents.** An item's links go with its memberships and attachments in `ItemDependents`, so Delete forever, the retention purge and pack removal all clean up. A type's sources go through a new `TypeDependents` port from the retention purge of types. Both call `System`-only use cases in the enrichment module, and the graph module still imports nothing from it.
- **Soft deletion keeps them.** An item or type in Recently deleted keeps its links and sources, so restoring it keeps the match and the choices.
- **Before the row, in their own transaction.** As for memberships and attachments: if the purge stops part-way the item or type is still in Recently deleted and is purged again.
- **Existing orphans are removed once.** A migration deletes links whose item and sources whose type no longer exist.

## TMDB is the second enrichment source (2026-12-01)

Films, TV series and people (#366), with the owner's own key. It is off until `enrichment_tmdb.enabled` is turned on and does nothing without the token.

- **Seasons and episodes (2026-12-13)** are records of their own, known by their series' number with theirs (`1396-2-14`). TMDB searches neither by name, so the words name the series, with numbers after it to narrow (`Breaking Bad S5E14`), and its best match is taken; with no season number an episode search lists the first season's. A series and one of its seasons are read in one request. A pasted season or episode address is read. Neither is found by a shared identifier, and an episode carries no IMDb number, which TMDB would need a second request to give.

- **The token is a deployment-only secret.** `MENAGERIST_ENRICHMENT_TMDB_READ_TOKEN` is TMDB's "API Read Access Token", sent as a bearer header and never logged, returned, stored or put in `.env.example`. A lookup without one fails with a plain message before any request, and a refused token (401) says so rather than "unreadable".
- **Non-commercial, and said so.** TMDB's terms allow personal use only. The setting's description, the deployment guide and the credit line carry that, and it is the person's key and account, not the project's.
- **Pictures are live first.** A result's poster or photo is read through the same server route as covers, at TMDB's published `w185` size, and kept no longer than the browser's day. No picture address is in a fetched record, so nothing can save one as an item's image. Values a person applies are their own data; the risk that this counts as caching beyond TMDB's six months is accepted for personal use, and is to be revisited if the project is ever offered as a service.
- **Pictures may be saved too (2026-12-07).** TMDB's terms make no difference between a picture and any other content: the six-month limit on keeping "any information" covers both, and the risk was already accepted for the text a person applies. So `ProviderInfo.pictures_saveable` is true for TMDB. Until a cover can be saved (#364) it changes nothing: pictures are still shown live and a fetched record still carries no picture address. The flag is opt-in and per source (default false), and each provider sets it explicitly with the reason: Open Library true (its covers are the first offered), Wikidata true (its pictures are Commons files, whose licences allow copying while the credit stays with the copy, which a saved picture keeps). Saving is still only a private copy for the person's own use, and is to be revisited with the rest of the risk if the project is ever offered as a service.
- **A record can be found by its number.** A pasted themoviedb.org address, `movie/603` or `tmdb:603` looks that one record up and nothing else. A bare number is looked up and also searched as a title, since a film can be called "1984". TMDB numbers films, series and people separately, so another kind's address finds nothing. The rule lives in the domain (`tmdb_identifiers`), in the backend only: the search box needs no copy of it.
- **A source words its own hint and credit.** `ProviderInfo.search_hint` and `attribution` reach the link search through the item's sources, so the browser holds no source names.
- **TMDB's own field names.** Films, series and people each keep TMDB's names (`title` or `name`, `release_year`, `cast`, `directors`, `creators`, `known_for`), so a type maps them as it does Open Library's. A person's `known_for` ranks their roles by votes and leaves out appearances as themselves, which would otherwise be all talk shows.
- **Not yet done.** The approved TMDB logo that its terms ask for beside the credit: it is TMDB's artwork to download from its brand page, so it is not in the repository yet.

## Open Library also searches authors (2026-12-01)

A second kind for the source, `author`, so a type for people can be enriched like TMDB's `person` (and, later, a book's authors can be connected, #368).

- **Name or id.** A name uses `/search/authors.json`; a pasted `OL…A` id looks that author up directly and finds nothing else, in the same way as a TMDB number. Books are unchanged.
- **Photos through the same route.** The result's picture reference is the author id, and the image route asks for `/a/olid/<id>-M.jpg?default=false`, so an author without a photo is a 404 and the row keeps its empty box, never a stand-in picture. A reference is a cover number or an author id and nothing else reaches the address.
- **Open Library's own field names:** `name`, `personal_name`, `alternate_names`, `birth_date`, `birth_year`, `death_date`, `death_year`, `bio` (plain text, whichever form the record uses) and `url`. Works are not fetched: that is a separate request and is left for connections.

## People carry their numbers in other databases (2026-12-01)

An author at Open Library and an actor at TMDB can be one person (an actor who has written a book), and a name does not say so: Open Library often lists a second, nearly empty author of the same name. Both sources agree on the person's IMDb and Wikidata numbers, so an author now has `imdb_id` and `wikidata_id` (from Open Library's `remote_ids`) and a TMDB person has `wikidata_id` beside `imdb_id`.

- **Recognition is by number, never by name.** These fields are what a later step uses to offer a person already linked at one source their record at the other, and to make a book's author and a film's cast the same item (#368). Nothing matches on them yet.
- **Plain fields.** They map to an item field like any other, and a missing number is empty, not an error.

## A type lists its sources in an order (2026-12-01)

A type can use several sources (an author at Open Library and a person at TMDB, for the same kind of item), so the order matters (#965). Each type source has a `position`, from 0, set by the order of the list when a type's sources are saved, so the list a person makes is the order kept. Existing types keep the order they were shown in: by provider.

- **The first is used first.** It is the first the item page lists, and the one Quick capture (#958) will use by default.
- **Where two give the same field, the first wins.** A later source only fills a gap. This is the rule the review follows already, as it leaves a field that holds a different value unticked; showing which source a value came from, and when a later one differs, is a later step.
- **Order is edited in the type editor** with move up and move down buttons, not drag and drop, so it works by keyboard and on a phone.

## An About page credits the sources that are turned on (2026-12-01)

TMDB's terms ask for a notice and its logo in an About or Credits area of the application, not only beside its results (#366). Settings has an About page for any signed-in person: the version, a link to the source and a Credits list.

- **A credit shows only while its source is on.** The page reads the list of turned-on sources, which the server already filters, and each source brings the credit it asks for (`attribution`). It reads no setting itself, and a source that is off is not used, so it is not credited. Every member holds the permission to list sources, so this is not an administrator view.
- **Where the source lives is for signed-in people.** `GET /system/about` gives the name, version and repository link; the link comes from the build, which only the server knows, and until now only the diagnostics detail carried it. The name and version stay public as before.
- **The notice is TMDB's own wording from its terms** ("uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB"), not the shorter form its FAQ gives.
- **TMDB's approved logo** sits beside its notice, unaltered and small. A source's logo is the file `frontend/src/lib/credit-logos/<source key>.svg`, picked up by name, so adding one is adding a file. Open Library's own logo is shown the same way. Its developer pages state no rule about its logo or credit, so showing it is our choice, not a requirement; it is the logo from openlibrary.org, unaltered. In the dark theme logos sit on a light backing, since both have dark lettering.
- **Each credit links to its source.** `ProviderInfo.website` is the address the source's name links to.
- **Credits are declared by each source,** as `ProviderInfo.attribution` in its provider, not stored: the providers list returns the credit of each source that is turned on, and the link search, the review and About read it from there.

## Behind a proxy, every checked address is tried, not only the first (2026-12-01)

The outbound client resolves a name itself and connects only to addresses it has checked are public, so a name cannot be pointed at a private address between the check and the connection. Behind a proxy it used to try only the first of them, on the reasoning that the proxy makes the connection and a second address could not be tried from here. That failed for TMDB on a network whose proxy has no IPv6 route: the first address was IPv6, the proxy could not open a tunnel to it, and the request failed while an IPv4 address would have worked (#975).

- **Each address is a separate tunnel,** so a later one can still be tried. The addresses alternate between families, the first family seen going first (RFC 8305 section 4, with its recommended First Address Family Count of 1), so a host with many addresses of one family does not use every attempt on them.
- **The sign that an address did not work is the proxy saying so** (a failed tunnel). A proxy that does not answer at all is not retried per address, since each address would meet the same proxy, and a connect timeout to it is a timeout.
- **Direct requests are unchanged** apart from the alternating order: an address that does not connect is followed by the next.
- **No Happy Eyeballs engine, and no staggered attempts.** RFC 8305 section 5 starts the next attempt after a delay (250 ms recommended) without waiting for the first to fail, and cancels the rest when one connects. Ours are in turn, so an address that hangs costs a connect timeout (5 seconds by default, a setting) and the whole request stays inside its 30-second total. An engine would need a connected socket handed to the HTTP library, which its transports do not take, and behind a proxy the connection is the proxy's. Revisit if hanging addresses show up in practice.
- **Not covered:** RFC 8305 section 7, IPv6-only networks with NAT64 and DNS64, where an IPv4 address has to be reached through a synthesised IPv6 one. This client does not do that; on such a network a proxy or the network's own resolver has to.

## A lookup across the sources, not tied to an item (2026-12-01)

Until now a source was only searched from an item, so the item had to exist before anything could be looked up (#979). `POST /enrichment/lookup` takes some text and answers with one group for each turned-on source and kind that some item type of the person is set up for, each with its best five records and the items already matched to them. It creates and links nothing.

- **Only kinds the types use are asked.** A person with no type for people never has TMDB's people searched; the request count is the number of source and kind pairs in use, not the number of types, however many types share a source. A source an administrator has not turned on, or that this server no longer has, is left out.
- **The sources are asked together; the database is read one thing at a time.** One group's records are matched to the person's items with one read (`list_for_records`), so the statements a lookup makes do not grow with the types or the matches: one read of the type sources, and one read of matches for each group. A Postgres test holds this with thousands of rows, and an in-memory one holds the fan-out and the concurrency.
- **A source that cannot be asked is a group with a `failure`,** not a failure of the lookup: the others still answer. Only an unreachable source and a throttled one are treated so; anything else is a bug and still fails.
- **`POST`,** like the item search, because it asks outside services. Blank text is refused before any is asked, and long text is cut to 200 characters. Each group carries its source's credit, so the page showing it can credit the source.
- **What a record can become** is the type ids on its group: the person's types set up for that source and kind. Choosing among several is the page's job.

## TMDB also searches film collections (2026-12-01)

A fourth kind for TMDB, `collection`, labelled "Film collections" so it is not mistaken for a collection of a person's own items. TMDB groups the films of a series (Back to the Future, James Bond, Star Trek) into collections, with their own search, their own page addresses and a record that lists the films.

- **Name or address.** A name uses `/search/collection`; a pasted `themoviedb.org/collection/264-...` address or `collection/264` looks that one collection up. TMDB numbers collections separately from films, so a film address finds no collection.
- **Rows** show the collection's overview and poster, since a collection has no year of its own.
- **Fields:** `name`, `original_name`, `overview`, `parts` (the films' titles in the order they came out, films with no date last), `part_count`, `first_release_year`, `last_release_year` and `url`. The films are names, not links to records: connecting a collection to its films is for connections (#368).

## One card for a record a source offers (2026-12-01)

The link search drew each result as a button holding the whole row, which left no room for a link to the record at its source, and cut long titles short (TMDB's "Star Trek: The Next Generation Collection"). A result now has a `SourceRecordCard` (#366, #979).

- **The source says where the record lives.** Each candidate carries a `url`, the record's own page on the source's site (TMDB `/movie/603`, `/collection/645`; Open Library `/books/OL…M`, `/authors/OL…A`). It is built by the provider from the record's id, so it is always the source's host and a person can look at the record before choosing it. The cache version was bumped, as the stored result changed shape.
- **The card shows a record and takes the action as a slot,** so the link search ("Link", "Choose"), the lookup ("Open", "Add as Film", "View on TMDB") and the item's Sources card can share it. A button in the slot stretches over the card, which keeps the card the click target while the source's name, with a small icon ("TMDB ↗"), stays a link of its own to the record at the source (a link cannot sit inside a button).
- **Titles wrap.** A name is never cut short with an ellipsis; the detail lines already wrapped.

## The search popup runs a few actions (2026-12-01)

Typing "add item" or "sign out" found nothing, so reaching a command meant leaving the keyboard (#534). The popup has an Actions group, after Pages.

- **A short, fixed list in the browser,** like the pages list, so nothing is asked of the server: Add an item (opens quick capture, as `n` does), Add a collection (opens the New collection form on the Collections page, through `?new=1`, which is then taken off the address), Use the light, dark or device theme (three actions, not a toggle, so the result is never a guess), Show keyboard shortcuts, and Sign out. Each matches on its name and on keywords ("logout", "dark mode", "hotkeys"), and every word of the query must be in the name or keywords.
- **Only what the person may do is listed.** Add an item needs the permission to write items, Add a collection the permission to write collections; the rest need none.
- **Nothing hard to take back runs from one choice.** Sign out asks first in a dialog; the theme actions are undone by choosing another.
- **They rank below results.** An action scores half what a page would for the same match, so a stray word never puts a command above a result that matches as well; with no tie to break they sit after the pages in every page's order.
- **The shortcuts help has one shared open state** (`shortcutsHelp`), as quick capture has `captureController`, so the `?` key and the popup open the same dialog.
- **Where this leads:** the same group can hold the lookup's "Add as Film" and "Open" (#979), which are also results that run something instead of navigating.

## Settings are choices; what a person accumulates goes in the memory store (2026-12-20)

Hidden per-person settings had become the place for anything a person's account had to keep across devices, so a list that grows by use (turned-down name suggestions, #344's recents) sat beside real choices such as the time zone. A setting is a value a person picks and replaces whole; the store holds lists the app adds to on their behalf (#1547).

**Audit of the per-person settings (2026-12-20):**

| Setting                                                       | Kind                                                                                                    | Where it lives            |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- | ------------------------- |
| `datetime.*`, `maps.*`, `enrichment_schedule.scheduled_check` | choices, shown on Preferences                                                                           | settings                  |
| `home.collections`, `home.totals`, `home.cards`               | the person's Home layout, edited by hand and replaced whole, with a set limit                           | settings (hidden)         |
| `enrichment_schedule.waiting_seen_at`                         | one "last looked" timestamp, not a list; moved with the others so every "last seen" marker has one home | memory store              |
| `name_matches.dismissed`                                      | a list that grows, up to 500, last write wins across devices                                            | moves to the memory store |
| recent searches and opened results (new)                      | lists that grow and are bounded                                                                         | memory store              |

**The store:** a per-person table of entries under a list key, each with its own key within the list, a small value and the server's timestamp (`memory_entries`, `/me/memory`). A catalogue in code (`memory/domain/memory.py`) names each list, its limit and the shape of an entry; a new list is one line. A device sends what changed on it since its last sync, oldest first; the server stamps each change with its own clock and the last to arrive wins, so a device with a wrong clock cannot put entries out of order (UTC does not help there: it only removes time zones). It then drops the oldest entries past the list's limit, so the store stays bounded whoever writes it, and returns the list. Forgetting is an entry marked removed, kept until it falls off the list, so another device that still holds the entry is told to drop it and does not send it back. The browser keeps a copy and writes to it first; it syncs with plain requests on sign-in, when the search popup opens, when the tab regains focus or the network returns, and shortly after a change. There is no push channel (SSE and WebSockets were considered and left out: nothing needs a change to appear within seconds). The turned-down suggestions and the "last opened" time moved here from settings by migration (#1547).

## The search popup remembers what was searched and opened (2026-12-20)

With the field empty the popup shows the last few searches and results a person opened, so getting back to something needs no typing (#344).

- **Kept in the browser, under the account.** `palette-recents.ts` stores the newest six searches and six opened results in local storage keyed by the signed-in person's id, so another person on the same device sees none of it. Blocked or damaged storage remembers nothing and never throws. Following a person between devices needs the server, and is #1547.
- **What counts.** A search is remembered when a result is chosen from it or "See all results" is used, not on every keystroke. Items and collections are remembered as opened results; the title is the one seen then.
- **Rows are ordinary rows.** Each is a popup option, so the arrow keys, Enter and screen readers reach it as the other groups; a recent search fills the field and runs again, a recent result opens. A last row clears both lists.

## Making items from records, a list at a time (2026-12-01)

The lookup (#979) and the search page (#990) let a person add the record they found as an item, and several at once. The step is one module, `createItemsFromRecords`, used by both.

- **For each record, an item named after it, in the chosen type, matched to the record.** It uses the calls that already exist (create an item, match it to a record), so nothing new is asked of the server, and a failure is that call's own.
- **One record at a time, and each record's result is its own.** Matching asks the source for the record, which the server holds to the source's rate, so the records are not made in parallel. One that cannot be made leaves the rest made; one that is made but cannot be matched stays as an unmatched item, said so in the answer. The summary the person reads counts each.
- **The new item arrives with its review open.** An item page opened with `?enrich=<source>` opens that source's review as soon as its sources are read, when the item is matched to it, and takes the parameter off the address, so reloading does not open it again. It is a parameter, not hidden state, so any page can send a person there.

## A lookup can name the kinds to look in (2026-12-01)

The lookup asked only the kinds that some item type of the person uses, which hides TMDB's people and film collections from anyone with no type for them. `POST /enrichment/lookup` now takes an optional `kinds` list of source and kind pairs (#979).

- **Named kinds are asked whether or not a type uses them,** and a group says which types could take it: none, for a kind nobody uses, and then a result can be opened at its source but not added. Without `kinds`, the kinds the types use, as before.
- **A name that is not a turned-on source's kind is left out,** as are a source that is off and one the server no longer has. An empty list asks nothing; it is a choice of none, not a fall back.
- **At most twelve, and a repeat is one.** Each kind is a request to an outside service, so a lookup names few; more is refused at the door.

## The lookup lives in the search popup (2026-12-01)

> Replaced on 2026-12-02 by [The search popup hands sources to the Sources page](#the-search-popup-hands-sources-to-the-sources-page-2026-12-02): the lookup moved to a page of its own, and the popup keeps one row that opens it.

A person can look their words up at their sources from the search popup (#979). The `/search` page (#990) will use the same pieces.

- **A row, not an automatic search.** "Look up “…” at your sources" is the last result row, and only when a source is turned on. A lookup is a request to an outside service, so it runs when chosen, never as the person types.
- **The answer replaces the popup's own results, with a way back.** It is a section of its own (chips for the kinds, then a group for each kind) rather than rows in the list, so each record keeps the whole card: picture, lines, link to its source and an action. Typing again, or going back, returns to the popup's results.
- **The first lookup names no kinds; ticking a chip names exactly those ticked.** The first answer says which kinds the person's types use, and those are the ones ticked, so the chips always show what was asked.
- **One action for each record,** by `recordAction`: open the item already matched to it, else add it (a choice of type when several take it), else nothing. A record added opens its review (`?enrich=`), as when items are made from records.
- **The credit stays in view.** The notice and logo each source asks for sit at the foot of the section, outside the scrolling list.
- **The card wraps its action below the text when the row is narrow,** so a phone gets the full width for the title and lines.

## Enrichment sources share one settings section (2026-12-01)

Each source has its own settings group (`enrichment_tmdb`, `enrichment_open_library`), so the server settings page listed them as separate, unrelated entries wherever they first appeared. A settings class can now name a `section`, which gathers several groups under one heading.

- **A section is a heading over groups, not a new kind of group.** Variable names, setting keys and the group's own title are unchanged; `section="Enrichment sources"` is set once on `EnrichmentProviderSettings`, so a new source joins it by subclassing.
- **The API says it,** as `section_title` on each setting (null for a group on its own), so the page, search and the generated reference agree. Search links that name a group still work: the page opens the section holding it.
- **Each source keeps its own switch, cache and rate limit,** because they differ by source; the section shows each under its source's name.
- **The generated `docs/settings.md` and `.env.example` follow:** the groups of a section sit together under one heading, each as a sub-heading.

## Enrichment sources report their health from real calls (2026-12-02)

A revoked key, an expired token or an outage at a source has to show on the Status page, as the outbound proxy line does (#895, #376). Each source gets one line under **Enrichment sources** on the admin detail view (`/api/v1/system/health/ready/detail`).

- **Passive, not active.** `CachedProvider` records the outcome of every call that goes out to a source (`SourceHealthLog`): the time of the last success, the time and kind of the last failure, and how many calls have failed in a row. A cached answer records nothing. The Status page never calls a source: a probe would spend requests against a limit of one to three a second, could cause the rate limiting it reports, and would send traffic to a third party just because someone looked at a page.
- **The kinds are fixed words** (`unreachable`, `timeout`, `rate-limited`, `unreadable`, `key-missing`, `key-rejected`), carried on `ProviderUnavailableError.failure`. No query, title, ISBN or key is ever recorded.
- **When it warns.** A source that is off has no line at all, since off is neither healthy nor unhealthy, and with none on the group is not shown. One that is on warns after three failures in a row with no success between (`FAILURES_BEFORE_WARNING`), and at once when it needs a key and has none, since it can never work. Health only ever warns: readiness never fails because of a source.
- **Where it lives.** One small entry per source in the shared short-lived store (`enrichment_health`, kept 30 days and refreshed by use), next to the throttle rows. Reading, changing and writing it is not atomic, so two calls ending together can lose a count; the streak only decides when to warn. An empty store after a restart reads as "not used yet", which is the honest answer, and a store that cannot be reached drops the outcome rather than fail the lookup.
- **Whether a key is set** comes from the provider (`has_api_key`), so the line can say a key is missing without the key ever leaving the provider.

## A source's records are paged one kind at a time (2026-12-02)

The Sources page (#990) needs more of a kind than the lookup's best five, so one source's records of one kind can be paged through. Searching outward at the sources, rather than only from the search popup, is the direction: the popup goes back to a person's own things, and the background check (#362) and a record's page (#1009) build on the same pieces.

- **The lookup stays a fan-out of first answers.** `POST /enrichment/lookup` still gives each source and kind its best five, and now says `has_more` for each. It asks each source for one record more than it shows, so the end of a kind is told from a full group without counting.
- **The rest of one kind is a list of its own,** `POST /enrichment/sources/{provider}/kinds/{kind}/search`, in the shape of `POST /nodes/search`: `text`, `cursor` and `limit` in the body, `items` and `next_cursor` back. It is a `POST`, as the lookup is, because it asks an outside service, and a `GET` must not: it carries no protection against another site asking it, and browsers may fetch one ahead.
- **The cursor holds the source's position.** The sources only page by position (TMDB by pages of 20, Open Library by an offset), so the shared `Cursor` gains `at_position`, opaque to clients like every cursor. No offset appears in the API. A provider's `search` takes an `offset` internally; TMDB reads the pages that hold the window and stops at one that is not full.
- **No sort and no total.** The order is the source's own ranking, and TMDB's search cannot be sorted, so the list offers no `sort` rather than one that reorders a single page. The sources count their matches loosely, so there is no total either.
- **Bounded.** A page is 1 to 20 records, one source page, and paging stops 200 records in; past that a better search finds more than paging would. Each page is one or two requests to the source, through its cache and throttle.

## The search popup hands sources to the Sources page (2026-12-02)

Looking things up at the sources from inside the search popup (#979) crowded it, worst on a phone (#1000), and could only show a few records of each kind. Searching outward is a job of its own, so it has a page (#990), and the popup goes back to a person's own things.

- **One row, while a source is on.** "Search your sources for “…”" sits above "See all results in Items" and opens `/sources?q=…`. With no source turned on there is no row.
- **The popup asks no source.** Nothing it shows needs an outside service, so typing in it never spends a source's rate.
- **The Sources page reuses what the popup had.** The record card, the one action for each record (open, add or nothing), the credits and adding a record (`addFromRecord`) are shared; the popup's own lookup section and its kind chips are gone, the page's kind tabs taking their place.
- **The Sources page searches as the person types, after a pause.** 700 ms after the last key, and only from three characters, so the sources are asked once for the words rather than for every key; a line under the field says it is searching. Search and Enter still search at once. A search made while typing replaces the address, so Back does not step through every pause; one asked for (Search, a kind, See all) is a step of its own.

## One thing is recognised across sources by the ids they share (2026-12-02)

An item can be matched to one record at each source, but nothing told that a film at TMDB and the book it is based on at Open Library, or two editions of a book, are the same thing to the person's collection (#1010). The Sources page (#990), a record's page (#1009) and the background check (#362) all need to.

- **A match keeps its record's shared identifiers,** as `scheme:value` text in one form per scheme: `imdb:tt0133093`, `wikidata:Q83495`, `isbn:9780441172719`. An ISBN-10 is kept as the ISBN-13 that names the same book, so both forms meet. A value that is not a valid id of its scheme is dropped, so a typo never joins two things. `record_identifiers` holds the rules.
- **They come from what the sources already send.** TMDB's films, series and people already fetch `external_ids` (IMDb and Wikidata); Open Library's editions give ISBNs and its authors IMDb and Wikidata ids. Matching or applying a review keeps them on the link; a link made before has none until its record is fetched again (the background check will fill them in).
- **Kept on the link, not in a table of their own.** A Postgres text array with a GIN index answers "which of my links share any of these ids" in one read with no join, and an id only ever belongs to its link. Undo keeps them too, so undoing an apply from another record puts the old ids back.
- **Search results use what the search gives, never more requests.** Open Library's book search returns each edition's ISBNs, so a book found there is recognised as an item matched through any source. TMDB's search returns no shared ids, and fetching each result to get them would cost a request per result, so a film found by search is recognised only through a match at TMDB itself. A record's own page fetches the record anyway, so it will recognise it everywhere.
- **"Is this yours?" reads twice, whatever the number of records:** the matches at the record's own source, then the matches anywhere that share one of its ids. An item is listed once, its own source's match first.

## The scheduled tasks page reads schedules afresh (2026-12-02)

> Replaced the same day by [Settings are never kept between requests](#settings-are-never-kept-between-requests-2026-12-02): no settings are cached across requests, ticks or commands any more, in the API or the worker.

Outside a container the server runs one process per CPU core, and each keeps its own settings cache for a few seconds (`CachedSettingsReader`); saving a setting clears only the cache of the process that made the save. Straight after saving a schedule, the page's reload could be served by another process and show the old schedule until the next poll, up to 30 seconds later (#1023).

- **The API reads schedules with a reader of its own for each request** (`get_schedule_source`): its cache starts empty, so the request reads the saved settings once and nothing older. The scheduled tasks list and the Status page's scheduler checks use it. It is one small read of the instance settings per request, on an admin page polled every 30 seconds.
- **The worker keeps the shared, cached reader** (`build_schedule_source()` with no reader): it reads the schedules on every tick, and a changed schedule taking effect a few seconds later there is harmless.

## Settings are never kept between requests (2026-12-02)

Each server process kept saved settings for five seconds (`CachedSettingsReader` with a TTL), and a save cleared only the cache of the process that made it. With a process per CPU core, a page shown straight after a save could be served by another process and show the old value: a schedule (#1023), a source turned on or off, and any other setting the API reads. The cache saved one small, indexed read, which was not worth a value that could be wrong.

- **A reader lives for one request, worker tick or command.** `get_settings_reader()` makes a new one each time it is called and nothing keeps it. A reader still reads each owner's saved rows once while it lives, so a request that reads several settings reads the database once.
- **What lives longer takes the way to make a reader, not a reader.** The enrichment providers (built once per process) and the worker's schedule source ask `get_settings_reader` for a new reader for each question, so a source turned on or a rate or schedule changed through any process is seen by the next question.
- **No invalidation.** With nothing kept, the settings use cases no longer take an `on_changed` hook and the settings API clears nothing after a save.
- **Cost.** One read of the instance settings per request that reads a setting, and per worker tick. Both are small and indexed.

## A source record has a page of its own (2026-12-03)

Opening a result on the Sources page showed the record alone. A record's page (#1009) shows what its source states is linked to it, and which of those the person has, so both kinds of missing connection show: what they lack that relates to what they have, and what they have that is not joined up.

- **One provider call, `record(kind, external_id)`,** returns the record, the source's longer summary and its linked groups (`RelatedRecords`: a key, a label in collector's words, the kind of its records and the records). Only links a source states as facts belong there, never its recommendations or "similar" lists.
- **What each source gives.** TMDB, in the one request a fetch already makes: a film's directors, writers, cast and the collection it is part of; a series' creators and cast; a person's films and series, most voted for first, without appearances as themselves; a collection's films in order. Open Library: a book's authors and more by its first author (without the book itself, which takes a third request), and an author's books, those with most editions first. Each group shows at most 20.
- **Cached and throttled like every lookup,** so a page someone opens often costs nothing extra.
- **"Yours" is the same two reads as the lookup's,** per group, and now checks the kind: a source may number each kind on its own, so TMDB's film 603 is not person 603. That check also corrects the lookup and the Sources page.
- **Each group names the person's item types whose saved sources take its kind,** so a missing record is added as one of them and filled through that type's mapping, as on the Sources page. A group no type takes shows its records without Add.
- **Pictures come from every source the person's matching items are linked at:** the record's own first, then the same thing's at up to three other turned-on sources. One that cannot be had (a source down, busy or without it) is left out; it never fails the page.
- **`POST /enrichment/sources/{provider}/kinds/{kind}/records/{external_id}/lookup`.** A `POST` action because it asks outside services. The rule is now in API_STYLE as well.
- **Not yet:** Connect, which joins a record you have to this one with the right relationship, comes with #368. The Open Library series a book belongs to is not offered, since Open Library has no dependable series data.

## Another edition of a book is shown, not matched (2026-12-03)

A book matched to one Open Library edition showed as missing wherever a source listed another edition of it (#1036), since editions have their own ids and ISBNs.

- **Editions stay distinct.** Each edition is its own copy and can be its own item, so another edition never makes a record yours, and two editions are never merged.
- **Open Library's work is kept with the shared identifiers,** as `olwork:OL45804W`, on search results, fetched books and matches. Its search and the work lookup already return it, so it costs no request. It lives in the identifiers a match already keeps (with undo and the cache), but `record_identifiers.works` and `same_thing` keep it apart: "is this yours?" reads only `same_thing`.
- **Each looked-up record also lists `edition_item_ids`:** the person's items holding another edition of its work, one read more and only when a record names a work. The search popup, the Sources page and a record's page all read it through `looked_up`.
- **A match learns its work the next time it is fetched or reviewed.** The cache version was bumped so cached results gain theirs at once.

## Trivy scans the image, the lock files and the Dockerfile (2026-12-03)

CodeQL reads our code and Renovate keeps dependencies current, but nothing looked inside the built image, where the base image's operating system packages live (#956).

- **Trivy runs from its official image, pinned by digest in one place** (`.github/actions/trivy`), never through the Trivy GitHub Actions. In March 2026 their tags were hijacked (GHSA-69fq-xp46-6x23), and workflows that pinned `trivy-action` by commit were still hit through the `setup-trivy` tag it pulled inside. A Renovate rule updates the pin after a fortnight and never automerges it. The vulnerability database and checks are cached for a day.
- **Where it runs.** `build.yml` scans the image it built. `ci.yml`'s "Trivy: lock files and Dockerfile" job scans `uv.lock`, the `package-lock.json` files and the Dockerfile on every pull request and push to `main`. Both are part of **CI passed**, so they are required without a ruleset of their own. `trivy.yml` scans the published `edge` image weekly, because a CVE can be disclosed against an image that has not changed; it raises alerts and never fails.
- **What fails, and what is only reported.** A HIGH or CRITICAL finding with a fix fails when it is in a package our lock files choose (Python and npm, in the image or the lock files), a Dockerfile misconfiguration as serious, or a secret baked into the image. A finding in the base image's own packages is reported, not failed: its fix is a newer base image digest, which Renovate already proposes after three days, and failing would block every unrelated pull request until then. Renovate cannot flag such a bump as a security fix, since the advisory databases it reads cover language packages, not what is inside an image; Trivy's alert is what says so.
- **Where findings show.** Every finding, every severity, goes to code scanning, beside CodeQL's, and closes once a later scan no longer has it. `build.yml` stays read-only, so `ci.yml`'s "Report the Trivy scans" job uploads the image's report and the repository's, and sums up both scans in one pull request comment (`scripts/trivy_comment.py`: what blocks, what the base image brings, what has no fix yet). The scan jobs upload nothing to code scanning themselves: that report job is not part of **CI passed**, so an upload fault cannot block a merge or stop the vulnerability check (an upload failed with `GITHUB_BASE_REF environment variable must be set` on a pull request opened as its stack was created, and left the check unrun). Fork pull requests are scanned but get the summary in the job summary only. A pull request that does not build the image ships `main`'s, so the published `edge` image is scanned and uploaded as its `trivy-image` report: code scanning then compares like with like instead of warning that the configuration is missing.
- **Secrets:** the image is scanned for them, since a file baked into it is something the pre-commit hook never sees. The repository is not: the pre-commit hook already stops a secret before it is committed.
- **`.trivyignore.yaml`** lists findings to skip, each with a statement of why and an expiry date, so it is reviewed again. It starts empty.
- **Not scanned:** the Compose files, which Trivy has no checks for.

## Dates are read from text in one place (2026-12-03)

A source's birthday (`1964-09-02`) could not fill a Date or a Partial date field, and an author's "9 Sept 1964" fitted nothing (#1050): enrichment had no date kind, and its partial date took only a bare year. The import read more shapes, with its own patterns.

- **One reader, `shared_kernel/dates.py`,** used by enrichment's converters and the import. It returns the parts the text gives, so "December 2026" is `2026-12`, never the first of December, and fits a Partial date field but not a Date field.
- **The documented shapes are read by pattern first** (`2019`, `2019-08`, `2019-08-19`, `08/2019`, `Oct-18`, `19/08/2019`), three numbers in the day and month order the import asks for. Anything else goes to `python-dateutil`, which knows month names and finds a date inside a longer line ("Born 3 December 1965 in London"). It is asked twice with different default dates, and a part that differs between the two answers was filled in, not written.
- **Nothing is guessed.** A year must be written in four digits (dateutil reads "90" as 1990), a day with no month is refused, and an impossible date (`1964-02-30`) is refused. Words it does not know are skipped, so "c. 1964" is 1964.
- **`python-dateutil` over `dateparser`:** small, with only `six` beside it, where `dateparser` brings many languages and relative phrases ("last Tuesday") we do not need, at a far larger size in the image.
- **Enrichment gains a Date target,** so a full date fills a Date field and as much of one as is written fills a Partial date field.

## Changes are kept as history, written with the change (2026-12-04)

A change overwrote the row and the old value was gone, and nothing told a person's own edit from an enrichment (#832, #1066).

- **A table written in the same transaction** (`history_entries`, a repository in `GraphRepos`), so history cannot disagree with the data and nothing runs in the background. No outbox yet: it earns its place with a second consumer, and entries are shaped like events so one can follow.
- **An entry says who and why.** The actor (and whether through a token) and a `cause` (`edit`, `enrichment`, `import`, `bulk`, `system`), since a bulk run acts as the person; a `run_id` groups one run. It belongs to the owner of what changed. `item_ids` holds both ends of a connection, so it shows in each item's history.
- **Changes are per field, old and new** (`shared_kernel/changes.py`: `snapshot`, `changes_between`, `tracking`). A missing `old` is an addition and a missing `new` a removal, apart from a null; lists and objects are kept whole. JSON Patch was rejected for keeping no old values, and merge patch for not telling removal from null. Keeping both is what lets a later undo restore a value only where it has not changed since.
- **`at` is the subject's own `updated_at`,** copied rather than read from the clock again.
- **Full backups keep it;** deleting an item for good removes its entries.
- **Use cases record it** (`record_history.py`: `record_created`, `record_item`, and `recording_item` around a change). Causes: enrichment and import set their own through the item commands, which the API leaves as `edit`; bulk delete and tagging share a run id; removing or promoting a field on a type is `system`. Deleting an item type clears it from its items in one statement and is not recorded yet; it belongs with item type history (#832).
- **Connections** are recorded the same way and show in both items' histories. Connecting several at once shares a run id but stays the person's edit; a removal keeps the type and details as `old`, so it still reads. Purging a deleted connection leaves its history, as both items remain.

## A save that changes nothing keeps the time (2026-12-04)

Every edit method called `touch()`, so writing back what was there moved `updated_at`: Home said the item was just updated, other open copies went stale, and no history entry could match the time (#1069).

- **One rule on the mixin:** `with entity.changing():` compares every field but the times before and after, and stamps only a difference. Edits use it.
- **Events still stamp:** a sign-in, a fetch, a re-hash and a run or import changing state happened, whatever the fields say.
- **Changes held elsewhere call `touch()` themselves,** and only when real: a collection is stamped when its membership actually changes. A preset's version moves only for a different definition.

## Items keep when their owner last worked on them (2026-12-04)

`updated_at` moves for any change, so a bulk run or an enrichment pushed items up Home's "Pick up where you left off" though nobody had opened them (#1067).

- **`edited_at` on the item,** moved only by the person's own work: their edits (connecting several at once included) and an enrichment of one item, which they reviewed. Bulk actions, imports, system changes and any enrichment run (it carries a run id) leave it. Adding a connection counts for the item it was added from, not the other end.
- **A column, not a search of the history,** so filtering, sorting and paging cost what the other dates cost. It is a third date in conditions and sorts (`edited`, `edited_at`), shared with the frontend through `shared/contracts/query-shapes.json`.
- **Existing items start from `updated_at`;** an imported one has none until it is worked on, and Home leaves it out.

## A media file that cannot be deleted is left, not raised (2026-12-04)

Removing an example pack sometimes answered 500 (#562): another request was reading a cover's thumbnail, and Windows refuses to delete an open file. The row was already deleted and committed, so the error only broke off the rest of the removal. `LocalFilesystemMediaStorage.delete` now tries each file on its own, logs one it cannot remove (`media file left behind`) and leaves it to `media.remove_stray_files`, which already clears files whose row is gone.

## An item's history is read a page at a time, in the words of its fields as they are now (2026-12-04)

`GET /nodes/{id}/history` lists an item's entries and its connections', newest first (`after`, `limit`, `sort=created_at`), for whoever can see the item (#1068). It reports an `action` (`created`, `updated`, `added` and so on) beside `subject_kind`, not the stored dotted kind.

- **Values are stored raw and worded on the screen** with each field's current definition: its title and its type's formatter (stars for a rating, money with its symbol), lists and checklists as what was added, removed or ticked.
- **A field's type may have changed since.** The editor only allows safe switches (anything else is a new field, the old one archived), and a value of another shape than the field now holds is shown as stored, never read as the new type. The kind at the time is not recorded; that belongs with item type history (#832).

## A source that asks for time is left alone (2026-12-04)

- **`Retry-After` on a 429 or 503 pauses the whole source** (and Wikidata's lag reply), in every worker: searches, records and pictures are answered "try again" without a request, while remembered answers are still given. Without the header, nothing changes.
- **An hour at most** (`MAX_PAUSE`), so a mistaken header cannot switch a source off for days.
- **The pause is its own entry in the short-lived store,** expiring by itself, so recording another call cannot lift it; the process that was refused also keeps it in memory for when the store is down. The Status page shows the source as waiting.

## A connection type may be a subtype of another (2026-12-04)

- **Like item subtypes** (#1106): `parent` is the slug of a top-level connection type of the same person; one level only, never itself.
- **Each subtype keeps its own wording and direction** ("Parent of" is directed, "Partner of" is not), which item types have no equivalent of.
- **A subtype uses its parent's fields, then its own,** and an end it does not limit takes its parent's limit. Responses give what it defines and, as `effective_*`, what it uses; connections are checked against the latter.
- **Naming a parent in a connection condition or a related grouping covers its subtypes,** each read with its own direction. Several hops follow whichever of the family has a direction. A holding relationship's contents and path follow only the type named.
- **The parent travels with the type,** in bundles, example packs, catalogue entries and backups, as an item type's does. Exporting a subtype brings its parent, and an import creates parents first.
- **A subtype may not reuse a field key of its parent,** and a parent with subtypes cannot be deleted. Changing a parent touches no connection.

## The enrichment queue has its own Status line (2026-12-04)

- **Counts alone** (`scheduler:enrichmentQueue`, with the other queues): runs waiting, with a warning when one has not moved for an hour or one failed in the last day. No owner, item or record appears.
- **Beside the job's own scheduler lines,** which say whether the job runs; this says whether the work in it moves. It never fails readiness.

## An id kept in an item's fields counts as a shared id (2026-12-04)

- **So an item linked nowhere can still be linked** (#1108), by a value in a field whose key or name says ISBN, IMDb or Wikidata, or a link to its page at IMDb or Wikidata in any field. Each is checked as a source's would be (an ISBN by its check digit).
- **Nothing else is read as an id:** a number in some other field is not trusted.

## An enrichment queue runs work over many items (2026-12-04)

- **A run is a row** (`enrichment_runs`) with its items and a result for each one done; linking is its first kind, bulk enriching a later one (#1108, #362).
- **One heavy-lane job** works it a minute at a time, taking the run left longest, then asks for itself again, so people take turns and imports and backups are not held up. It is also scheduled every 15 minutes, in case a request for it was lost.
- **Pause and cancel take effect after the item in hand.** A run left running by a restart carries on. The worker and the person both change the row under a lock.
- **A busy source is waited for** up to a minute, three tries; longer goes to the item's review. Any other failure is recorded against the item and the run goes on.
- **Undo removes only links still as the run made them:** not re-pointed, nor filled from.
- **Runs are not backed up,** like waiting imports; the links they made are.

## Bulk linking makes only the links that are certain (2026-12-04)

- **One record by shared id, or no link** (#1108): the same asking as suggestions. Several candidates are left to pick, and a source that cannot be asked or read is reported.
- **Starting a run is the person's confirmation,** which is why these links, unlike suggestions, are saved without a click each. They change no values, never replace a link, and are recorded so a run can be taken back.

## An item's other matches are suggested, never made (2026-12-04)

- **From the ids kept with the item's matches** (#1103), so a matched source is not asked again. Only the item type's sources are suggested; other turned-on sources may be asked, to supply an id two of them need to meet.
- **One record or nothing:** several answers suggest none, and names are never guessed from.
- **The person confirms** through the ordinary link route, which refuses to replace a match. Matching changes no values.
- **Asked for, not on opening the item:** the request is a `POST` the interface sends after a match or on a button.

## A record is found at other sources by shared ids alone (2026-12-04)

- **Each source answers `find(kind, ids)`** and no source names another (#1043). "Find at your other sources" asks every other turned-on source about the record's ids; nothing is guessed from names, and nothing is created or linked.
- **A source's own record numbers are shared ids** (`tmdbmovie`, `tmdbtv`, `tmdbperson`, `olauthor`), stated by the source itself and by Wikidata.
- **One more round bridges:** a source that found nothing is asked again if the others gave ids not yet heard. Only a single answer teaches ids, since several are not surely the same thing. Two rounds at most.
- **Authors and people are the same sort of thing**; films, series and books match only their own kind.
- **It is a button, not part of opening a page,** and a `POST`, so no requests go out unasked. A source that cannot be asked says so beside the others' answers.
- **Open Library is asked for an author only by their own id** (whether its author search takes another database's id is not yet confirmed), and for a book by ISBN, or by its work, which gives one edition of it.

## Wikidata gives films, series and books too (2026-12-04)

- **Kinds are named as TMDB and Open Library name theirs** (`movie`, `tv`, `book`, `person`), and so are fields that mean the same thing, so sources can be combined (#965).
- **Another source's id is looked up as a statement:** an IMDb id or link, a TMDB address or `tmdb:` number for the kind it names, an Open Library work or author. A bare number is searched as words.
- **A kind is a list of classes** (`haswbstatement:P31=a|P31=b…`): Wikidata files a record under the narrowest class and the search cannot follow subclasses. A rarer class is missed by name, and by id too.
- **A book is the work, not an edition:** its date is when it was first published, it has no ISBN, and its Open Library id is the work (`olwork`), which never makes an edition yours.
- **Several release dates give the earliest,** as precisely as it is known. Running time is taken only when stated in minutes. Names are in English.
- **Credits are records of people** on the record's page (directors or creators and cast; authors), 20 a group. A series' directors are left out: they are listed per episode.
- **Whole records are asked for five at a time,** as one can run to hundreds of kilobytes.

## Wikidata is a source of people first (2026-12-04)

A person's birth date, places and ids are best held by Wikidata, which also names the ids other databases use for them (#1091).

- **The action API only** (`www.wikidata.org/w/api.php`): a search filtered to humans (`haswbstatement:P31=Q5`, so an episode about someone is never offered) and `wbgetentities`. An IMDb person id is looked up as a statement; a Wikidata id is read directly. What a person types has the search engine's own syntax taken out.
- **Dates keep their precision** (day, month or year); anything coarser or before the common era is left out. A preferred statement wins and a deprecated one is never used. Places and occupations take a second request for their names, in English.
- **No pictures:** they are on Wikimedia Commons under licences of their own (#364).
- **"Powered by Wikidata" sits beside its credit** (`credit-logos/wikidata.svg`, "Powered by WIKIDATA (plain).svg" from Wikimedia Commons, unaltered). Wikidata's data access page offers these badges and asks for credit although CC0 requires none, without implying endorsement; the credit links only to Wikidata and carries a trademark notice. The Status page gives the source a globe.

## All of a type's sources are reviewed side by side (2026-12-05)

Each source had its own review, and nothing decided what happens when they differ (#965).

- **One comparison** (`combined_review`) serves the combined review and, later, one-click enrich. Values are compared by meaning only where meaning is certain: text whatever its case, accents and spacing, dates by how much of them is written, lists entry by entry. Anything else differs.
- **The type's source order decides** what is proposed; a fuller date completes one that agrees with it, whichever source gives it.
- **Typed values are never overwritten** without being picked. A value picked from a later source stays while that source still gives it.
- **Lists merge** after the person's own entries. Each match keeps a digest of every list entry its source has given (`enrichment_links.given`), so a removed one stays removed, also after matching another record.
- **A source that is off, unmatched or down is left out and says so.** Applying reads the sources again, writes the item once and gives one undo for the item and every match.

## A source can fill fields an item alone has (2026-12-05)

A value with no field to go to was lost, and fields of an item's own were invisible to enrichment.

- **An item's own fields are targets** like its type's. A review can also **propose a new one**, which apply adds with its value in the same write; one undo removes both.
- **The choice is kept on the item's match** (`enrichment_links.own_mapping`), never on the type's sources, whose other items lack the field. A field can be moved to the type later, as any field of an item's own can.
- **Nothing is specific to a type:** the kinds offered for a new field come from the shape of the value.
- **Field shapes** written outside the editor (imports, enrichment) come from one place (`shared_kernel/field_shapes`), pinned against the editor's by `shared/contracts/new-field-schemas.json`.

---

## Sources say what their fields are called (2026-12-05)

A source's field is placed by the same key or label first. Failing that, the singular or plural of
its name matches, then any other name the provider declares for it (`ProviderInfo.field_names`).
The names belong to the source, never to an item type, and a looser match never takes a field
another source field already has, or tags.

---

## A review can add a choice (2026-12-05)

- A value that names none of a choice field's options is offered as a new choice, unticked. It is
  added only with a value that uses it.
- A type's field changes for every item, so offering and adding need the permission to change item
  types; an item's own field needs only the item.
- A field using a saved choice list is not offered additions: the list may serve other fields.
- Undoing the apply takes the value back and leaves the choice, which others may have picked since.

---

## Enriching in one go fills only what is certain and empty (2026-12-06)

- A source is certain when the item is matched to it, or its shared ids find exactly one record.
  Several records, or none, leave that source to a review.
- A source with no saved mapping starts from where the review would place its fields, by name and
  kind, and the type keeps that once the fields are written. Tags are never guessed. A source
  with nothing that fits is left to a review.
- Only an empty field is written, a list too: a value a person typed, or a list they started, is
  never replaced or added to. A field a source differs on is listed as skipped for the review.
- It writes through the same apply as a review, so one undo token takes the whole go back.
- A search result counts when it shares an id with a record the item is already matched to, or is
  the only result with the item's exact name. Where the item holds a year (the first one in a date
  field), the result must also be of that year, which is how remakes are told apart; the year is
  read from the first line a source gives, not a summary that may mention other years.

---

## A field can name the source that wins for it (2026-12-06)

- A type's source order is the default for every field. A source can also be ranked for a field it
  names: those that name it go first, by their places, and the rest follow the type's order.
- The rank is stored on each source (`field_rank`, field key to place from 0), so it moves with the
  source and needs no table of its own.
- The editor offers one preferred source per field, only for fields two sources or more send
  somewhere. It is held as that source's place 0 for the field.
- The order decides which source's value a review proposes and which one-click enrich fills.

---

## An item type's display and behaviour choices are a `settings` object (2026-12-08)

- `attributes_schema` describes a type's fields. How a type looks and behaves (whether its cards
  show a source's picture, whether its page puts connections first, how its cards show a picture)
  is not about fields, so it lives in its own `settings` column on the item type and is a typed
  object in the API, not keys inside `x-menagerist`.
- A type stores only the choices it has made. The API also returns `effective_settings`: each
  setting is the type's own choice, else its parent's, else the default, worked out on the server
  so no client re-implements the inheritance.
- Sending `settings` on an update replaces all of the type's own choices. A value outside what a
  setting allows is refused with the setting named.
- `layout`, `required` and `highlights` stay in `x-menagerist`: they are about the fields.
- The menagerist bundle carries a type's `settings` as written. Example packs and the catalogue
  cannot set them yet.

---

## Enriching can keep a source's picture, and undo takes it away (2026-12-08)

- The combined review has a Pictures group: the picture of each source read whose terms allow
  keeping its pictures (`pictures_saveable`; TMDB's do not, so it offers nothing), each with its
  source and a tick. A picture the item already holds a copy of is marked saved and not offered.
- Ticked pictures are kept as the item's own photos, and the first becomes the cover only when the
  item has none. An item that has a cover keeps it unless the person picks the picture as the
  cover instead.
- Pictures are kept after the fields are written, one at a time, through the same upload that
  checks size and type for any file. One that cannot be kept is reported without stopping the rest,
  and the fields are written either way.
- The undo token also names the files an apply kept, and an undo deletes them. An apply of only
  pictures can be undone too.
- The review says that a picture may carry its publisher's rights.

---

## Taking back what a source gave one field (2026-12-08)

- The Sources card lists the fields that still hold what a source gave, each with a Take back
  button. It clears just that field, and the same undo toast as an apply follows.
- Only while the field still holds what the source gave. A value the person has edited since is
  theirs and is refused (409); in a list, only the entries that source gave go, so entries the
  person added, and ones another source gave, stay. A name is never cleared.
- The link forgets that the source gave the field (its digest, target and given entries), so the
  next review treats the field as new. Nothing else about the link changes.
- Take back always clears; it does not restore an older value, which would need the before-value
  kept far longer than the undo window.

---

## MusicBrainz is an enrichment source, held to one request a second (2026-12-08)

- Three kinds: **releases** (one issue of an album: label, catalogue number, format, barcode and
  track list), **albums** (the release group) and **artists** (a person is born and dies; a band
  forms and disbands).
- MusicBrainz allows an application one request a second, so every lookup is one request: a
  release is read with its artists, labels, tracks and album in the same reply, and the setting
  for lookups a second cannot be raised above 1. A record page shows a release's artists but no
  artist's discography, which would need a second request.
- A track list maps to a list field, one line a track ("3. Title (3:27)", numbered by disc when
  there are several), at most 500. A repeating group of title and duration is not a target of the
  mapping step yet, so it is not offered.
- Its ids join the shared ones: its own (`mbrelease`, `mbgroup`, `mbartist`), a release's
  `barcode`, and the IMDb and Wikidata ids it links an artist to, so a person found at TMDB or
  Wikidata is recognised here.
- Cover art comes from the Cover Art Archive, shown live and never kept (`pictures_saveable` is
  off), since it carries its owners' rights. An administrator's contact in
  `MENAGERIST_HTTP_CONTACT` is what the User-Agent MusicBrainz asks for carries.

## VIAF names people and organisations (2026-12-10)

The world's libraries file one name many ways, and VIAF joins their authority files into one cluster per person or organisation, with the ids other databases share (#1283).

- **The documented API, no key** (`viaf.org`, the OpenAPI at `developer.api.oclc.org/docs/viaf/openapi-external-prod.yaml`): its security block allows an unauthenticated call, and every read sends `Accept: application/json`. Without that header the same address answers with the website. A search is `/viaf/search` over `local.personalNames` (people) or `local.corporateNames` (organisations) only (a plain `local.names` search returns book titles too), sorted by `holdingscount` so the widely held name comes first, in the lighter `BriefVIAF` form: a whole cluster for a famous name is 400 KB, a brief one a tenth of that. `startRecord` pages it.
- **Names that hold every word are ranked first.** VIAF matches a word anywhere in a cluster's headings (a merged work title, a related name) and ranks by how widely held a name is, so a search for "tolkien" put Peter Jackson and Fran Walsh third and fourth. Within a page, a name whose own headings hold every word typed (ignoring case and accents) comes before one that only mentions them. Nothing is dropped, so paging is unchanged.
- **A cluster is read at `/viaf/{id}`**, and by another database's id at `/viaf/sourceID/WKP|Q892` (Wikidata) or `/viaf/sourceID/ISNI|…`, which is how it is found for an item that states those ids. An unknown number is a 404, and a number that is not digits is a 500, so only digits are sent.
- **Its JSON is XML turned over**: keys carry an XML prefix numbered afresh in each reply (`ns2:`, `v:`) and changed in 2025, a list of one is the bare value, and a typed value is `{"content": …}`. `viaf_records.plain` strips the prefixes once so nothing else reads them.
- **Two kinds, `person` and `organisation`, each searching its own index.** One kind for both put organisations among "All people" and gave no way to ask for only studios or publishers; two cost one more request in an Everything search. A number, a Wikidata id or an ISNI answers only for the kind asked, so a person's number is not found as an organisation. Places and titles in VIAF are left out. A heading is written the way a library files it (`Tolkien, J.R.R. (John Ronald Reuel), 1892-1973`), so the name is shown in the order it is said, without the dates, which are their own line. Occupations are the Library of Congress's, as they are in English.
- **Its ids join the shared ones**: its own number (`viaf`), and the Wikidata id and ISNI the cluster states, so the same person at Open Library, Wikidata and here meet.
- **No pictures**, and its credit is the ODC-By attribution. No logo is shown: the one on its website is OCLC's.

---

## A connection type's slug can be renamed (2026-12-10)

**Decision:** `PATCH /edge-types/{id}` takes a `slug`. In one transaction the type, the owner's connections (deleted ones too), subtypes, the searches saved in smart collections, and the totals saved on collections and on people's Home, move to the new slug. A slug already held by another of the owner's types, or by existing connections, is refused.

**Rationale:** the slug comes from the first label typed, so a typo or a change of mind stayed for good, and deleting the type means removing its connections first.

**Tradeoffs:** history entries keep the slug they recorded. Nothing outside the app is changed: saved API calls, bookmarked searches and a pack or export made earlier still name the old slug, and importing one brings the old type back. The graph module reaches saved searches through a port (`StoredQueries`) that only the command-side repositories carry. Item type slugs stay immutable.

---

## MusicBrainz and VIAF show their logos beside their credits (2026-12-10)

**Decision:** `credit-logos/musicbrainz.svg` is `MusicBrainz_logo_mini.svg` from the MetaBrainz design system, and `credit-logos/viaf.svg` is [VIAF icon.svg](https://commons.wikimedia.org/wiki/File:VIAF_icon.svg) from Wikimedia Commons. Both are unaltered and only name the source.

**Tradeoffs:** neither source asks for its logo. Commons marks the VIAF drawing public domain, though the mark is still VIAF's (OCLC), and no licence file was found for the MetaBrainz design system. If either owner objects, deleting the file removes the logo.

---

## Locations: a plain value, searched with PostGIS, and providers the administrator chooses (2026-12-10)

Decides #913, ahead of the location field (#912).

**Value:** a field of `kind: location` holds an object, as money does: `{ "lat", "lon" }` in decimal degrees (WGS 84), with optional `label` (a place name or address as text), `source` (`typed`, `device`, `lookup` or `photo`) and `accuracy_m`. It may be a group sub-field. Coordinates keep at most six decimal places (about 0.1 m).

**Distance:** the great-circle (haversine) distance on a sphere of radius 6,371,008.8 m. That rule alone decides whether an item is within a distance, in SQL and in the in-memory evaluator, with one contract in `shared/contracts`. An index only narrows which points the rule is applied to, so it cannot change a result. PostGIS's spherical distance differed from the rule by at most 5 parts in a billion over 100,000 pairs.

**Database:** PostGIS where it is there, chosen so that areas ("what did I find inside Cornwall?") can follow points. Areas and routes are not in the first version of the location field.

**PostGIS is optional.** An upgrade never fails, and the app never refuses to start, because the database lacks it:

- The points table is plain PostgreSQL and is always created. Without PostGIS, distance search answers from it with the haversine rule and no index: the same results, slower on a large collection (not yet timed). Areas are unavailable, and say why.
- The app detects what the database offers. There is no setting, which could disagree with it.
- System status warns when PostGIS is missing and says how to add it. Readiness does not fail: an optional feature must not mark the container unhealthy.
- The extension and the index are created at startup when they can be and are missing, not only in a migration, so adding PostGIS later needs no other step. Where the database user may not create the extension, status says so.

**Storage:** the item's attributes stay the source of truth. Each location is also written, in the same transaction, to a points table (item, field, owner, latitude, longitude), because every field has its own key inside the attributes and no single index can cover them. What counts as a point is domain code, which the repository applies on every save; a restore rebuilds the table and backups leave it out. A search by place is answered from the table alone (reading the item's value as well made a page of results within 5 km take 1.3 s on 200,000 items, against 0.1 s without), with an ordinary index on field and latitude when there is no PostGIS. The columns are plain numbers; a GiST index on the owner and the point as `geography` (with `btree_gist` for the owner) serves both "within a distance" and "nearest". A function used in the index must name PostGIS's types and functions in full (`public.geography`): PostgreSQL 18 builds indexes with a restricted search path.

**Image:** the compose files, which new installs copy, move to `postgis/postgis:18-3.6-alpine`. The official images are built for amd64 only, so a commented line beside it names the community [`imresamu/postgis:18-3.6-alpine`](https://github.com/ImreSamu/docker-postgis) for arm64, as [Dawarich](https://github.com/Freika/dawarich/blob/master/docker/docker-compose.yml) does. Both stay on Alpine, so an existing database keeps its data: swapping `postgres:18-alpine` for the PostGIS image over a test volume kept the sort order, passed an index check and enabled PostGIS with no warnings. The arm64 image has not been run.

**Measured:** 300,000 points, 70% in 200 clusters, one owner holding 98% of them and a second the rest; one CPU and 1 GB on a desktop PC; median of five warm runs. "Within 5 km" returned the same 315 points every way.

| Method                                 | Within 5 km | Nearest 50 | Index |
| -------------------------------------- | ----------- | ---------- | ----- |
| Scan the items' JSON, no index         | 419 ms      | 470 ms     |       |
| `cube` on owner and x, y, z            | not timed   | 0.7 ms     | 58 MB |
| PostGIS `geography` on owner and point | 9.7 ms      | 10.0 ms    | 40 MB |

The owner of the other 2% got "nearest 50" in 11 ms with PostGIS.

**Rejected:**

- **`cube` alone:** faster (about 1 ms against 10), no image change and no superuser, but it only does points. Areas would later mean moving to PostGIS anyway.
- **`cube` with `earthdistance`:** no better than `cube`, and needs a superuser.
- **Our own image** (`postgres:18` plus the `postgresql-18-postgis-3` package): it builds and runs for amd64 and arm64 from official sources, but we would have to publish and update it, it is 722 MB against 529, and being Debian-based an existing database would need a backup and restore.

**What it costs:**

- The database image grows from 304 MB to 529 MB.
- An existing install keeps working on its old image, and changes it when it wants the index or areas. A self-managed server needs PostGIS installed and a superuser to run `CREATE EXTENSION postgis`.
- Once the extension is enabled, the database needs an image that has PostGIS: going back to a plain one breaks it.
- Both ways, with PostGIS and without, need their own tests of the same contract.
- PostGIS adds a `spatial_ref_sys` table. The backup reflects every table, so it must skip that one.
- Development and CI move to the PostGIS image, and the integration tests run without it as well.

**Precision and privacy:** the exact point is stored. A location field says how much of it leaves the app: exact (the default), about 100 m, 1 km or 10 km (three, two or one decimal places), or left out. Rounding on save was rejected: a find spot or a hiding place rounded to 1 km cannot be found again, and nothing brings it back. The risk is what other people are sent, so (#925):

- Every export and shared link takes locations through one function that applies the setting, each with a test, and says what it will include before sending. Backups are not exports: they keep the exact point.
- A less precise field also leaves out the place name, which may be a full address.
- The same rounding applies where a place is shown (the item page, cards and maps), so a screen shared with someone gives away no more than a file would. Built so far: exact and the three rounded choices, for what is shown and for item and collection files. "Left out" is not built, and there are no shared links yet.
- Someone who is not allowed the exact point must not be able to search by distance from it, which would narrow it down.
- Photos can carry GPS data of their own, whatever the field says. Each person chooses whether it is taken out of what they upload (kept by default, because it cannot be put back), and can remove it from a photo they already have. The position is overwritten in the file, so the picture is not re-encoded. The file is the source of truth; the position is also kept with the photo's record, so a gallery's map does not read every file, and is never recorded for a photo stripped on upload. Videos are not covered.

**Providers:** map tiles come from OpenStreetMap unless an administrator changes or empties the address; address lookup is off until one turns it on.

- **Map tiles:** a URL template with its attribution text and highest zoom, defaulting to OpenStreetMap's own server so that maps work without setup (first decided as no default; changed with #918). Its [tile policy](https://operations.osmfoundation.org/policies/tiles/) gives no service guarantee, requires visible attribution, a `Referer` and caching, and forbids bulk or offline fetching: the app shows the credit, sends its origin as `Referer`, and only fetches the tiles of a map on screen. A browser showing a map tells the provider its IP address, and the tiles it asks for give away where the place is (to within a few hundred metres as the map opens, and about 50 m zoomed right in). That includes a field marked as less precise for exports, which #925 has to account for.
- **Address lookup:** a port, `search(text)` returning places (`lat`, `lon`, `label`, `attribution`), each provider declaring its key, rate limit and whether results may be stored, as enrichment providers do. [Photon](https://photon.komoot.io/) ships first, with a configurable address so a self-hosted one can be used; the public server asks for fair use and guarantees nothing.
- **Later:** Nominatim, whose [usage policy](https://operations.osmfoundation.org/policies/nominatim/) allows at most one request a second across all of an application's users, forbids autocomplete and requires an identifying `User-Agent`, which many independent installs cannot honour together on the public server. Keyed commercial hosts, whose terms have not been checked.
- **Google:** not in the first version. Its [geocoding policy](https://developers.google.com/maps/documentation/geocoding/policies) allows coordinates to be cached for 30 days only, which does not fit a place kept on an item, and its tiles need their own attribution and caching rules.

**Map library:** [Leaflet](https://leafletjs.com/) (BSD-2-Clause), loaded only when a map is shown. It draws raster tiles from a URL template, which is what the setting holds. MapLibre GL was passed over: it is several times the size and built around vector tiles and style documents, which would need more settings and a wider security policy.

**Still open for later issues:** how the points table is rebuilt when a field's kind or an item's type changes (#920). Timings on a Raspberry Pi have not been taken.

---

## Areas are searched with PostgreSQL's own polygons, not PostGIS (2026-12-13)

Changes the "Database" part of the locations decision (2026-12-10) for areas. PostGIS has not been added, and searching inside an area does not need it.

**Choice:** a saved area is polygons of rings of `[longitude, latitude]` corners kept as JSON, each polygon an edge and then its holes, as GeoJSON nests them. A search narrows the points table by the box round the outline, then tests each ring with PostgreSQL's built-in `polygon @> point`; a point is inside when it is in any polygon's edge and none of that polygon's holes, so parts may overlap. A flat list of rings, inside where an odd number covered a point, was tried first: it cannot tell a hole from a second part, so overlapping parts cancelled each other. The in-memory evaluator follows the same rule, and `shared/contracts/location-area.json` holds both to the same points.

**Why:** it works on a plain `postgres` image, with no extension, superuser or image change, and there is one way of searching to test rather than two.

**Trade-off:** edges are straight lines in degrees, as they are drawn, not arcs on a sphere, and an outline that crosses the 180th meridian is not handled. PostGIS can still be adopted later without changing what is stored.

---

## A copy's region is an ordinary field (2026-12-14)

**Choice:** an item says which region its copy is from in a field called Region, of any kind that holds text, as a person writes it ("PAL", "NTSC-U", "Japan"). Where a source gives releases by region (IGDB), the record is then read as that region's: its release date, on the platform named in a Platform field when there is one, and its title and box art where the region has its own. Australia and New Zealand fall back to Europe's, and a region with no date of its own to a worldwide one.

**Why a field:** other sources have regions and editions too, and a field is something a person can see, search, filter and set for any item, with or without a source.

**Trade-off:** the field is found by its name, so one called something else is not used. IGDB has titles and covers for Europe, Japan and Korea only, and the region is chosen by the person, not read from a barcode.

---

## A place picked by name keeps its outline (2026-12-14)

Changes "Areas and routes are not in the first version of the location field" (2026-12-10) for outlines; starts #1412. Routes are still not held.

**Choice:** a location value may carry `area`, the outline in the form a saved area has. Where area lookup is on, it is asked for when a person picks a place from the address lookup or applies a review that writes a named place, and kept only if it goes round the point. Automatic enrichment never asks, since the public service allows only lookups a person asks for. It is stored with the item, so it needs no service to show and is in exports and backups.

**The point is still the place.** Search, distance, maps of many items and totals use the point alone. An outline does not make a value different: the digest that tells whether a source or a person changed a field ignores it. A field of reduced precision drops it with the name.

**Trade-off:** a town adds a few kilobytes to its item and to every list that returns the item. It is not in the field's schema, so a value sent by the API is drawn only if it reads as an outline and is otherwise kept and ignored.

---

## Discogs values may be kept on an item, its pictures may not (2026-12-13)

Records, CDs and pressings (#1199), with the owner's own personal access token. It is off until `enrichment_discogs.enabled` is turned on. Its API terms (last updated 27 May 2025) divide what it returns into CC0 release data and restricted data.

- **Values can be applied to items.** Titles, tracks, credits, labels, formats and barcodes are CC0, and saving them onto the person's own item is the point of the source.
- **Pictures are shown live and never saved** (`pictures_saveable` is false), and a browser keeps one for six hours at most.
- **Lookups are kept for six hours at most,** which the setting enforces: the terms allow nothing shown to be older.
- **One request a second,** within the 60 a minute Discogs allows with a token.
- **The credit is shown where other sources' are** (2026-12-14). The terms ask for "Data provided by Discogs." directly beside its data with a link to the matching page. The full notice, which starts with that sentence, is at the foot of search results, record pages and reviews, and each record links to its Discogs page. A second line beside each use was judged not worth code of its own: what is saved onto an item is the CC0 release data.

## An ordered list is taken whole from one source (2026-12-13)

**Decision:** a review of all sources combines the entries of tags and multiple-choice fields only. An ordered list is treated like a single value: the first source in the type's order that has it, with the others there to pick. A combined field can also take one source's value instead; the response marks such a row `combined`.

**Why:** an ordered list is one sequence. Two sources' track lists put together listed every track twice, because the two write the lines differently.

**Cost:** genres or labels held in an ordered list field no longer combine. A tags or multiple-choice field does.

## TVmaze values and pictures may be kept, under CC BY-SA (2026-12-13)

Television series, seasons, episodes and people (#1403), with no key. It is off until `enrichment_tvmaze.enabled` is turned on.

- **Values and pictures can be kept.** The data is licensed CC BY-SA 4.0 and may be used for any purpose with credit and share-alike; its pictures may be linked to and cached indefinitely.
- **Credit and share-alike.** The source declares a credit naming TVmaze and the licence, and each record links to its TVmaze page. A person's library is their own private copy; passing on values saved from TVmaze, as in an export, is bound by share-alike, which Menagerist states and does not enforce.
- **One lookup a second,** within the 20 requests in 10 seconds it allows, since a lookup by another database's number is answered with a redirect.
- **Seasons and episodes** are records of their own. TVmaze searches neither by name, so the words name the series, with numbers after it to narrow (`Breaking Bad S2E3`), and its best match is read with all of them in one request. A season is known by its series' number and its own, since TVmaze does not say which series a season's number belongs to; a pasted season address is therefore not read.
- **Not yet done.** A series has no episode count: TVmaze leaves a running season's length empty.

## The Connections list reads one connection list route (2026-12-17)

**Decision:** Library › Connections is `GET /api/v1/edges` with `type`, `source_id`, `target_id` and `node_id` as filters (the item's own page uses `node_id` too, so one rule narrows both), and `q` matching the type slug, any text in the connection's details or the name of either end item. It sorts by `type` and `created_at`, like the other lists, and pages by page rather than scroll (§19). Remove is the existing `DELETE` with the item page's Undo (`restore`), one request per connection for a selection, up to the 200 an item selection takes.

**Place and field filters, and field sorts, are `POST /api/v1/edges/search`.** It takes the items' `{v, where, sort}` query (`parse_query`), narrowed to what a connection has: a field of a connection type (it names its `type`, so a field counts only on connections of that type or a subtype, place operators on a location field included), its `text` (the type, the details or an end item's name, the meaning of `q` on the list) or its `type` (a connection type and its subtypes), so the page's search box and type select join the filters as they do on Items. The sort is `created`, `updated`, `field` or `distance`. Anything else in `where`, or any other sort, is a 400 naming its path. A field that no longer exists matches nothing and is a warning, as for items. It reuses the item engine rather than a second one: the same operator tests (`_field_test`, `_value_matches`), the same keyset sort and cursor (`sort_expressions`, `after_clause`, `order_hits`, widened to take a connection row), and `ConnectionCondition.details`' own evaluation of a connection's fields. The in-memory and Postgres repositories run one set of scenarios (`test_edge_repository_search.py`). `GET /edges` stays the plain list the item page and the unfiltered Connections page read. The Connections page has the Items page's Filters dialog, chips and Sort by (`scope="connections"` on the same builder, offering only text, connection type and the types' fields), reading the plain list until a condition or a sort is set. The table's header sorts are gone with it: Added and Updated are in Sort by, and sorting by connection type is not offered, since the item query language has no such key.

**Tradeoffs:** `q` on the list reads the two end items' names with an `EXISTS` over `nodes`, which is slower than a filter on the edge alone but needs no stored copy of the names. A bulk remove is one request each, not a batch route, because a selection of connections is small and the item page's single removal already does exactly this.

## A connection type remembers where a source's link detail goes (2026-12-17)

**Decision:** The field a source's detail about a link (the part played, the job done) is kept in is saved on the connection type, per source: `x-menagerist.detail_fields: { "tmdb": "part" }` in the type's schema, beside its highlights (#1185). Connecting from a record uses, in order, the field chosen in the dialog, the one the type remembers for that source, and the only text field; with several and no choice it asks, and keeps the answer on the type once the connections are made. The backend checks only the shape (`check_meta_shape`: an object of names to keys); a key whose field has since gone is not an error and is just not used, so a type is never left unsaveable by a stale choice.

**Why here, and not in a table:** an item type's mappings are rows because they carry ranks and are read by the enrichment runs; this is one key per source, read only by the dialog, and the schema meta already holds a connection type's presentation choices. It needs no migration, route or permission beyond editing the type, which is what choosing a field for it is.

**Not done:** guessing a field by similar name. A source gives the detail's text, not a name for it, so there is nothing to compare a field's name with. Two connections to the same person in different roles stay one connection with both roles, comma separated (`detailValues`), as before.

## A collection can be a saved search over connections (2026-12-17)

**Decision:** `CollectionKind.CONNECTIONS` is a third kind, beside manual and smart. Its `definition` is a connection search, the same `{v, where, sort}` tree as `POST /edges/search`, and it lists connections, not items (#1502). `POST /collections` takes `kind: "connections"` with a `definition`; the kind cannot change afterwards, and `PATCH` may replace the search. It follows the smart-collection machinery: the definition is stored as sent after it validates, the count is capped at 1000 on the collection and exact on `GET /collections/{id}/items/count`, and stale parts come back as `warnings`.

**Why a port of its own:** `ItemLookup` and `DefinitionChecker` answer questions about items and the item query language. Connections have their own fields, conditions and sorts, so `ConnectionLookup` (`check`, `count_matching`) is a sibling port with an in-memory implementation and a graph bridge (`GraphConnectionLookup`), and the use cases choose by kind. It holds no items: adding or removing items is a 409, and it never appears among the collections an item is in.

**Renaming a connection type** rewrites the type, field and sort names in saved connection searches (`rename_connection_search`), through the same stored-query rewrite as item searches, which leaves them alone because their conditions mean something else.

**Not done:** bundles. A bundle's collection definitions are rewritten to stable item-type names, which a connection search does not use, so exporting one is refused with a 409 rather than written wrongly. An item search's "in collection" condition naming a collection of connections matches nothing.

## Importing a source again updates what you did not edit (2026-12-18)

An item an earlier import made is compared field by field with the source now, by the same `shared_kernel.three_way` rule the enrichment review uses. This is the second copy of the rule's callers, not of the rule: one `compare`, one `value_hash`.

- A field the source changed and you did not is written (`update`). A field you edited stays yours and keeps its old digest, so it is still known as edited next time. A field both changed stays yours and is listed as kept. A field that already agrees takes the source's digest.
- A blank value from the source never empties a field.
- The link's hashes are `value_hash` digests, as enrichment's are, not the earlier `content_hash` ones. Links made before this change have no matching digest, so on the next import a field where you and the file differ is listed as kept and nothing is overwritten.
- Connections between items already joined were already left alone (`connection_exists`), so a re-import does not double them.
- A row gone from the source is only reported unless the person ticks it, and only when they tick "This file is everything in the source" (`whole_source`), since a sheet can be split across files. Planning then lists each earlier item of the source whose key is not in the file as `missing`; an item you deleted is not listed, and a file with a row in error claims nothing, as that row would look gone. Ticking one (`delete_missing`, keys the plan lists as missing, ignored otherwise) plans it as `delete`, and applying soft-deletes it, as deleting by hand does, so it is in Recently deleted with its connections. There is no "delete everything missing" switch, since a truncated export would empty the collection; the link stays, so a later import says "You deleted this after importing it" until the key is restored.
- Covers need no rule of their own here: no import carries an image, the covers an example pack draws are its own, and a picture kept from an enrichment source is only ever saved when the person chooses it and never replaces a cover they set.

## A fill run reads first and writes only when told (2026-12-18)

**Decision.** A run can be of kind `fill` as well as `link`. The worker links each item as a link run does (where shared ids leave no doubt), then asks `ReviewAllSources`, the review a person opens, which fields it ticks by default and keeps their names on the item's result. Nothing is written. `POST /enrichment/runs/{id}/apply` then reviews each waiting item again and applies the defaults through `ApplyAllSources`, the use cases behind the review dialog, so the version check, the three-way compare (`shared_kernel/three_way.py`), the remembered hashes and the undo are the review's own. The defaults themselves are `CombinedRow.default_pick` and `fill_plan.default_values`, read by the server and the review dialog alike. Items that cannot be written are reported and stay waiting; the others are done.

**Why.** Writing across hundreds of items from a worker nobody is watching would make a run an edit with no yes; reading in the background and writing on a click keeps the person's say, and rereading at apply time means what is written is what the sources say now.

**Not done.** Pictures (a cover stays a per-item choice) and an undo for a whole run (each item's write has its own; undoing a run takes back its links).

## Items are checked on a schedule the administrator sets (2026-12-18)

**Decision.** The job `enrichment.check_linked` queues a fill run for each person over their items that no fill run of theirs covered in the last six days (`ScheduleFillRuns`), at most 1,000 a person a pass: items with a link first, oldest first, then items that have none yet but are of a type with sources (or a subtype of one). Its schedule is the instance setting `enrichment.schedule`, empty (off) by default. The run is the one a person starts by hand. Each item is first linked wherever a shared id leaves no doubt, as in any run, so an item whose own fields hold an id, or whose id a linked source states, gains its link; then the run reads what the sources would put in the item and lists it, so it shows up under "Waiting for you" and the Sources badge. It fills in nothing: the fields stay as they are until the person ticks them. Its runs are marked `scheduled`, and Sources names them "Scheduled check · …". Each pass records what it queued and what it left (items checked within the window and when the first is due again, items past a run's limit, people who turned it off) as the job run's result. An administrator's **Run now** sets the job's `every_item` input (`run_now_requires`), which ignores the six-day window: by hand the window only hid what was asked for. An item a run not yet over still holds is never queued again, so a second press does not ask twice; due items go least lately checked first, so items past a run's limit come first next time. The CLI applies `run_now_requires` as Run now does.

**Why.** A check nobody has to remember finds what changed at the source and links what an id proves, while a write nobody saw would make the background job an edit with no yes. Linking on a direct id is the one thing it writes because a person starting a run by hand gets exactly that, the link can be taken back with the run, and a name alone never links. An item with no id anywhere asks its sources nothing, so items that cannot be linked cost no outbound request. Six days rather than seven, so a weekly schedule that runs a little late once still finds the items due. The person's own switch ("Check my items") leaves them out of all of it.

**Supersedes.** The earlier form of this entry left items without a link out, and said the check wrote nothing at all.

**Not done.** An opt-in to fill in fields automatically.

## A bulk run follows each item type's sources (2026-12-18)

**Decision.** Starting a run over several items does not ask which source to use. Each item is linked at the sources its own type is set to use ("Enrich from" on the item type), as a person opening the item would be offered, and a run reports per item what it did, including the sources it could not read (`failed`).

**Why.** A selection can hold items of several types, and which sources suit each is already the type's setting; a second choice in the dialog would either override that for every type at once or leave some items with nothing to do. To keep to one source, turn the others off on the type, or select only items of one type.

## Discogs and TVmaze show their logos too (2026-12-13)

**Decision:** `credit-logos/discogs.svg` is [Discogs logo black.svg](https://commons.wikimedia.org/wiki/File:Discogs_logo_black.svg) from Wikimedia Commons, taken there from Discogs' own file, and `credit-logos/tvmaze.png` is the header logo from tvmaze.com. Both are unaltered and only name the source.

**Tradeoffs:** neither source asks for its logo, and neither was found to allow or forbid it. TVmaze's terms cover its data only. Commons marks the Discogs drawing public domain but trademarked, and the Discogs API terms could not be read automatically. If either owner objects, deleting the file removes the logo.

## A computed field is a typed expression tree, worked out when read (2026-12-19)

**Decision.** A computed field is defined by a versioned JSON tree (`{"v": 1, "expr": ...}`) of literals, fields of the item and calls of registered functions, and is worked out when an item is read or searched, never stored as a copy of data. The tree, the function registry's signatures and the type rules (`modules/graph/domain/expression.py`) are pure domain code. Evaluating it is the job of two adapters that must agree, a Python evaluator (the reference, used by the in-memory adapter) and a SQL compiler, as the item query is (`query_eval.py`, `query_sql.py`), and one set of scenarios runs through both. Anything that depends on today's date takes it as an argument, so the domain never reads a clock.

**Why.** A stored copy goes stale when a birthday is corrected, and a tree that is data can be checked, shown in a builder and compiled to SQL for search and sorting, where a function written in code could not. A tree with a version lets a text form be added later without changing what is stored.

**Missing values.** Any input may be missing. A function's result is missing when any argument is missing, unless its signature says otherwise (a fallback, a check for a missing value). A missing value is never an error and never a guess such as zero.

**Types.** Number, text, date, partial date, boolean and money. A date fits where a partial date is asked, not the other way round. Money never mixes currencies. A field kind not yet mapped to a type (such as a place or a multiple choice) cannot be used in an expression.

**Approximate.** A result carries a flag, set where it is only as exact as its inputs and passed on to anything worked out from it: `age` from a year or a year and month is whole years and marked approximate. The flag is for showing a value; search and sorting use the value alone, so the SQL form needs no flag. An age before birth is missing, not negative. Quotients are given to six decimal places, as aggregates are. An anniversary needs a month and a day, and a 29 February one is only today on 29 February.

**SQL.** `expression_sql.py` compiles a tree to a SQL value: a missing input is NULL and passes through, every cast sits inside a CASE that checked the JSON type and shape, and a date is checked for being a real day before it is built. A number is an exact decimal on both sides (Python's context is widened so a sum of two floats is not rounded), a quotient is rounded to six places half away from zero, and a number or a date written as text is missing on both. One set of cases runs through both and must agree (`test_expression_parity.py`); a test fails if a function is added that does not let a missing argument through, until the SQL form handles it.

**Saved as a field kind.** A computed field is a property of the type's schema with `x-menagerist.kind: "computed"`, its `expression` and its declared `result`, so it travels with the type's other fields, is inherited by subtypes and needs no new table. The one place a schema is checked (`check_meta_shape`) also checks each expression against the type's own and inherited fields, that `result` is the type the expression gives, and that computed fields do not read each other in a loop. The validator replaces a computed property with a schema that allows no value, so one can never be stored. A rating, duration, place or list cannot be read by an expression yet.

**Read with the item.** `GET /nodes/{id}` and the update answer carry `computed`, the item's type's computed fields worked out as of the request's today (the `Time-Zone` header, else the server's zone, as for relative dates in search). Lists leave it null, so a list never works out values per item. The values are part of the ETag, because an age changes with the date and not with an edit, so a cached copy is current only while they are; the update's ETag is built the same way so `If-Match` from a read still works. A stored definition that no longer fits its type (a field it read has gone) reads as missing and never hides the other fields.

**Built by choosing, not typing.** The formula builder (`formula-builder.svelte`, `formula-slot.svelte`) edits the tree directly: each place is a field of the item, a typed value or a nested calculation, filtered to what fits the type asked for, so a formula that does not check cannot be finished and nothing is parsed from text. The functions (names, the words shown, parameter and result types, a phrase for the sentence preview) and the type each kind of field gives live in `shared/contracts/expression-functions.json`; a backend test pins it to the registry, so a function added there cannot be missing from the builder. A new field's key is only settled on save, so the formula is rewritten with the final keys then. Connection types do not offer it yet, and the builder lists only the type's own fields, not a parent's.

**Searched as the kind it gives (#132).** A search filters and sorts on a computed field as its `result` type, with that kind's operators, so an age is a number and "at least 40" works. The resolved query carries the type's computed fields (`ResolvedQuery.computed`), and the field is in `field_kinds` under the kind it gives. Postgres compiles the expression (`computed_sql.py`) and writes the result as the JSON a stored value has (an amount as `{value, currency}`, a missing result as NULL), so every comparison, empty test and ordering is the stored field's own code, not a second set of rules; the in-memory adapter works the value out with the Python evaluator and feeds it through the same tests. One test file runs every case on both. The date is the request's (`ResolvedQuery.today`), as on the item page, and the approximate flag is ignored: only the value counts. There is no index, so the value is worked out per row, and only when a query uses it. A smart collection's own search is inlined into the query, so its computed fields come with it (`Expansion.computed`). Totals read the same JSON: a `ResolvedMeasure` carries the computed fields of the types whose source is one (`ResolvedMeasure.computed`), so an average age is the average of the worked-out ages, on both adapters, and the totals bar offers it like any number. Not offered: a computed field as the target of "compare with another field", on a connection, grouping a total by one (refused plainly), or in the text search over attributes.

**Counting connected items (#130).** A formula has a fourth kind of part beside a literal, a field and a call: `{op: "related", fn: "count", relationship, direction}`, a number (`domain/expression.py`, `Related`). It counts the live connections of the relationship and its subtypes the item has in that direction (`out` is the source end, `any` either, and a connection type with no direction counts at either end) to live items the viewer can see; a connection counts once, a relationship that no longer exists counts none, and with no viewer the step is missing. It reuses the rules of the `connection` condition's count rather than a second set (`RelationshipInfo.ends_at`/`counts`). Only the repository can know it, so the evaluator takes what each step gives (`evaluate(..., related=...)`) and every route supplies it the same way: Postgres as a correlated count (`related_sql.py`) inside the compiled expression, so search, sort and totals read it as they read any computed number; the in-memory adapter by counting `connected()` (`related_eval.py`); and the item page through `NodeRepository.related_values`, which both adapters implement. The viewer comes with the resolved query (`ResolvedQuery.scope`) and the connection types with it (`relationships`, `ResolvedMeasure.relationships`), read only when a computed field counts. It is worked out per row with no index, like every computed field. The builder offers "Number of connected items" among the calculations wherever a number fits, with a connection type and, for a directional one, a direction.

**Reading connected items (#131).** The same part also totals, averages, or finds the lowest or highest of a field: `{op: "related", fn: "sum"|"avg"|"min"|"max", relationship, direction, on: "item"|"connection", key, result}`. `on` says whether the field is one of the item at the far end or one of the connection itself (it holds fields of its own), so the edge-versus-target choice is written in the formula, not guessed. `result` is the type the field is read as, which the step declares (a sum or average of numbers; the lowest and highest of numbers or whole dates) because the far end can be any item type, so the formula cannot be checked against one schema on save; a value of another shape, a missing one, or an item the viewer cannot see is left out, and with nothing left the result is missing, never zero. An average is rounded to six places on both adapters. Postgres reuses the expression compiler's own reading of a field (`typed_field`) inside the same correlated subquery as the count, and the in-memory adapter the evaluator's `read_value`, so a field is read one way everywhere. Money is not read: its sum is per currency, which one value cannot hold. The builder reads the number and date fields of every item type (once per key, with the types that have it named) and of the connection types.

**Narrowing connected items (#346, 2026-12-22).** A related step takes an optional `where`: the condition group of a search (the JSON of a smart collection's `where`), so a step counts, totals or averages only the far items it holds for. "Members" and "members you own" are then two computed fields on any type, and nothing in the code knows about sets or series. It is about the items, never their connections, so it is refused with `on: "connection"`, and, as for a connection condition's own `where`, it cannot hold a condition on the far item's connections. `Related.where` is the group kept frozen with its keys sorted (`FrozenObject`), so the step stays hashable and two steps that differ only in key order are equal; the domain module cannot import the query language, which imports it, so `where_json` gives the JSON back and `parse_related_where` in `query.py` reads it. The domain layer takes no `json` module. It is parsed when the field is saved, so a malformed filter is refused then (`check_computed_fields`), not left to read as missing.

It resolves as a search of its own (`prepare_query(..., nested=True)`, once per distinct step, in `related_wheres`), so field kinds, item-type families and the `field_kind` form of a condition behave as in a smart collection; a _Status_ condition by key and kind covers every type that has one. The result travels with the relationships (`ResolvedQuery.related_wheres`, `ResolvedMeasure.related_wheres`, `NodeRepository.related_values(wheres=...)`). Postgres compiles it with the search's own compiler and re-points it at the far item the way a connection condition's filter is (`related_filters` in `query_sql.py`, applied in `related_sql`); the in-memory adapter runs the same conditions through `matches` (`related_matchers`). A filter that names a field that has since gone matches nothing, as in a search. One that no longer parses leaves its step missing. A filter is not itself resolved with filters of its own: a computed field it reads that counts with a filter reads as missing, which also rules out a loop through them.

**The builder offers it as "Which items" (#346).** A connected-items calculation that reads the items at the other end (not the connections themselves) shows a row with the conditions in words, "Only some…" to choose them and "Use every item" to clear them. Choosing opens the smart collection condition editor in a dialog (`QueryBuilder` with `scope="linked"`: an item's own conditions, no condition about its connections, no sort), over the same catalogue of item types and fields. The row keeps the stored group as the editor gave it, and the sentence under the builder says "only some of them" when a filter is set. A formula already stored with a filter keeps it when it is edited.

**Progress is its own field kind (#346, 2026-12-22).** A _Progress_ field reads two other number fields of the item, stored or worked out, named in its `x-menagerist` metadata as `done` and `total`, and the item page shows "14 of 20" with a bar (`fieldProgress`, `FieldProgress`). It holds no value, like a media set: validation refuses a stored one, it is not searched, and the figures stay where they are entered. Saving checks that both name a number field of the type (or its parent's), other than the progress field itself. It reads as nothing when a figure is missing or the total is not above zero, and past the total the bar is full and the figures say so. A new field's key is followed when it is settled on save, as for a formula. It replaces a short-lived `against` setting on a number: a person would have to find the setting on the figure being shown, and the figure could not be shown without also showing its plain number. The total is not special: a counted total or an expected count a person types in are both just number fields. A card can show it (2026-12-22): a progress field is highlightable, and a card reads "14 of 20" from the item's own attributes, so it appears when both figures are stored numbers. A worked-out figure is read from the item's `computed` values, which a list or search carries (see below). A field can be left off the item page (2026-12-22): `hide_in_view` in its metadata, switched on in the field's menu as "Hide on the item page", for any kind with something to show or work out. It hides the field from the page's view only; it stays in the form, so a stored figure can still be typed, and in formulas, progress fields, search and totals. Archived is different: that drops a field from all of them. A collection's totals can include it (2026-12-22): a total of a progress field is stored like any other, `{fn: sum, type, key}`, and the strip asks the server for the sum of the done field and the sum of the total field (`progressParts`, `measuredTotals`) and words the pair as "62 of 80" with a bar. The server needs no new function, because it already sums number fields, stored or worked out; so the aggregate contract is unchanged, and a progress total cannot be split (the dialog does not offer it).

**A value as plain text has one home (2026-12-22).** `fieldText(prop, value)` in `field-types/field-text.ts` words a field's value as a short line, or null when there is nothing to say. A kind words its own with `formatText` (renamed from `formatSummary`; money, dates, durations, quantities, multi-choice, checklists and, now, ratings as "4 stars" and yes/no as "yes" or "no"); anything else that is only words, numbers or a list of them is written as it is, and an object no kind words is skipped instead of reading "[object Object]". Cards (the highlights), the quick text of a query's conditions and totals all read it, so a value reads the same wherever it is a line. Search-match snippets still quote the matched text itself, and item history keeps its own wording for values whose type has since changed. The wording is pinned by `shared/contracts/field-text.json`: every field kind is in it once, with example cases or as having no wording of its own (a table, a media set, a worked-out or progress field, an unknown shape), so adding a kind fails the test until it is settled. Only the frontend reads it so far; the first server feature that words a value, such as a text export, must read it too.

**The Sets example pack shows it working (#346).** Nothing in the app knows about sets, series or runs. The pack `sets` (Sets: how many of how many) is a _Set_ type and a _Volume_ type joined by a _Part of_ relationship. A set's _Members_ counts every volume that is part of it, its _Owned_ counts the ones not marked Wanted (a connected-items filter on the volume's _Status_), a _Have_ progress field reads _Owned_ out of _Members_, and _Expected in all_ is a plain number for sets with volumes not yet entered. _Still missing_ is a smart collection of volumes that are Wanted and part of a set, and _Sets_ totals owned and members across every set. A set's card highlights _Have_, so it reads "4 of 6".

**Worked-out values on cards (#346, 2026-12-22).** A computed field is highlightable. A list or search response fills each item's existing `computed` field, but only for an item whose type shows a worked-out value on its cards (`highlights_computed`: a computed highlight, or a progress highlight reading a computed figure). They are worked out in one batch per type for the whole page (`computed_for_cards`; `related_values` takes many items and asks one query), never one query per card, and with the same rules as the item page, so a figure cannot differ between the two. Types that show nothing worked out cost nothing extra. `fieldText`'s sibling `computedText` words a value the way a stored one of that kind is worded.

**Not done.** Checking a subtype again when its parent drops a field it reads, offering a parent's fields in the builder, money and partly written dates of related items, and a text form (#127).

## Home says what changed while a person was away (2026-12-20)

After six hours or more away, Home shows a dismissable "Since you were last here" (#1109). It counts the person's items added, changed, deleted or restored since then by what did it: an import, an enrichment run, a bulk change, the system, or an access token (`GET /nodes/changes?since=`, from the item history of #1068). Their own edits are left out, and so is the enrichment of one item they reviewed (`counts_as_own_edit`): they know about those, and counting them would bury the news. A change made with a token counts whatever its cause, as it was not made by hand. It adds what is waiting on the Sources page, and a line when the app has been updated since the person last saw the version.

"Last here" is three one-entry lists in the memory store, not settings: when the person was last using the app (renewed at most every ten minutes while it is open, and when the tab is hidden), when they last dismissed the summary, and the version last told about. Each time is the server's, so it holds across devices. The last-here time stands still while a summary is waiting, so a reload does not lose it; dismissing moves it on. The one choice, "Show what changed since my last visit" (on by default), is a setting.

**Not done.** Which device made a change (nothing records it), failed backups (the backup list carries no status to count), and per-item detail: each line opens the Items page, newest change first.

## A person can leave their example items out of search (2026-12-21)

"Hide example items from search" (`search.hide_examples`, off by default, #538) is a per-person setting: example packs belong to a person, so it only ever touches their own examples. When it is on, the search popup's Items results leave out the items their active example packs own (`ListExampleEntities`).

The server does it, before the search ranks and cuts: `ListNodesQuery.exclude_ids` goes to the search engine as `exclude_ids` on `search` and `search_count`. Doing it in the browser would leave fewer rows than the cap and could hide real matches that ranked below the examples. The filter is answered by the engine, so it is refused with `ids` or a sort the engine lacks, rather than ignored.

Only the popup follows it. The Items page keeps its own Examples filter as the way to include or exclude examples there, and "See all results in Items" opens that page. Someone who may not read example packs has none to hide, so the setting changes nothing for them. The Example packs group in the popup lists packs that can be installed, not their items, so it stays.

## A photo is kept at several thumbnail sizes (2026-12-21)

A photo is kept as its original, the small thumbnail every photo has (320 pixels on the longest side), and, where the photo is big enough, a 640 and a 1280 one (#541). The asset response lists the larger ones in `thumbnail_sizes`, each with its width, height and address (`/thumbnail?size=640`), and the browser chooses between them with `srcset` and `sizes`.

They are made when a photo is staged and by the thumbnail regeneration run, which gives an older photo its sizes; until then it has none and keeps working from its one thumbnail. A thumbnail is never enlarged, so a size is kept only for a photo at least that big, and the first size a photo is too small for ends the list. Each size has its own cache key, from the thumbnail's hash and its size.

WebP only: AVIF costs far more to encode on a self-hosted server. Generating the files ahead of time keeps image work off the request path, at the price of disk space: on pictures of 0.5 to 1 MB, the two larger sizes add roughly 100 to 280 KB, and a phone photo is several times bigger than that. Backups leave thumbnails out, as before, so the sizes cost nothing there; an imported photo has none until its thumbnails are regenerated.

The item page's cover and the gallery's tiles use them. A photo with sizes shows its largest thumbnail where the original was shown before, and the original is left to the viewer, so a phone no longer downloads a full-size file for a cover. The covers on cards and in lists come from the list responses, which now carry the sizes too (`cover_thumbnail_sizes`, below).

## A person can favourite a collection (2026-12-22)

A collection can be a favourite, as an item can (#1561), and it is the person's own: it is a row in `collection_favourites` (`user_id`, `collection_id`, `created_at`; the pair is the primary key), filled in on a read as `Collection.favourite` and changed by `set_favourite`. Manual, smart and connection collections can all be favourites.

It is a table of its own, not `node_favourites` made to hold both. `node_favourites.node_id` is a foreign key to `nodes.id` with `ON DELETE CASCADE`, and a collection is not a node; a column holding either would lose the key, so deleting a collection would leave rows behind to clean up by hand. The collections module also owns its persistence, and sharing the table would make it reach into the graph module's.

The star is set on `PATCH /collections/{id}` with `favourite`, as an item's is. A request that changes only that leaves the collection, its last-changed time and everyone else's view alone, so the ETag carries the flag (it does not move `updated_at`). `GET /collections` takes `favourite`, true for the person's favourites and false for the rest; `item_id` and `kind` still apply.

A person's favourites are in their own backup and export, last in the table order, with `user_id` set to the importing account; an archive made before the table existed imports without any (`collection_favourites` is optional there) and `KEEP` in instance backups.

On screen: a Favourite button beside the collection's actions, a star on its card, and a Favourites filter on the Collections page (`?favourites=1`). The card's star is a mark, not a button, because the card is one link. **Not done:** a Favourites group on Home or the sidebar, and ranking favourites in the search popup.

## Favourites rank first in search (2026-12-22)

A favourite item or collection ranks above an equal match that is not one (#1567): `SearchHit.favourite` adds `FAVOURITE_BONUS` (3) to the match score, as being in the collection being viewed adds 5. Both together (8) stay under the smallest gap between two kinds of match (10), so a favourite never beats a better kind of match, only a tie, and a favourite in the viewed collection still loses to a prefix match elsewhere.

The flag is the person's own, read by the sources (`Node.favourite`, `Collection.favourite`), so another person's favourites never move the order. Each source still hands over its candidates in id order, up to five times the limit, so a favourite beyond that window is not lifted; the window is the existing limit of the ranking, not new.

The results do not show a star: only the order changes.

## Card covers use the larger thumbnails too (2026-12-22)

List, search and random responses carry `cover_thumbnail_sizes` beside `cover_thumbnail_url`: the cover's larger thumbnails, each with its width, height and address (the rest of #541). They come from the same cover lookup as the small one, so a list page costs no extra query: `ItemCovers.thumbnails` now returns a `CoverThumbnail` (the address and the sizes) in place of a bare address, and the media API's own response still builds them, so the shape and the address are worked out in one place.

The Items grid tile and the connection card on an item's page choose with `srcset` and `sizes`. The small thumbnail's width is not in a list response, so the browser's list is built from the larger sizes' shape (`coverSrcset`), which is exact because they are scaled from the same picture. The row card's cover is 48 pixels, so it keeps the small thumbnail and gains nothing from more; the map keeps its own single address. A cover with no larger ones gets an empty list and an `<img>` with no `srcset`, as before.

## A status check can link to the page that explains it (2026-12-22)

A readiness observation carries an optional `links` object (link relation to URI), the health-check draft's field of that name inside a check (#519). It is set only on a warn or fail row, with the registered relation `related`, and built from `api.public_origin` because the draft asks for absolute URIs; with no public origin there is no link, rather than a relative reference the draft does not show. The scheduler rows (overdue, queues, stuck, failing) point at `/admin/scheduled-tasks`, as there is no per-job view; the sign-in protection rows get a link when the locked sign-ins view (#520) exists.

The status page shows it as one text link under the warning, worded by `LINK_LABELS` in `status-display.ts` ("View scheduled tasks"), or "More information" for an address it has no words for. `shared/contracts/status-checks.json` lists the destinations (`link_destinations`); a backend test keeps what the check sends inside that list and a frontend test keeps every one worded. An address on the app's own origin navigates in the app; any other opens in a new tab with `rel="noopener"`, and only `http` and `https` addresses become links at all. The destination keeps its own access checks.

## Home lists a person's favourite collections (2026-12-22)

Home shows a "Favourite collections" group beside the Collections list: the collections the person has starred, by name, each with its count (#1566). It reads the `favourite` flag on the collection list Home already loads, so it costs no request, and it is absent, not an empty box, when there are none. It is separate from "Show on Home", which picks collections to show with their items and in the person's own order; the sidebar has no per-item groups, so it is left alone.

## A manual run can be given options, and a run says what it did (2026-12-22)

A job declares `inputs` on its `JobDefinition`: an attributes schema (field-type shape) with a default for every property, so a scheduled run and a plain "Run now" need no values (#738). This slice supports boolean, number and string inputs, the kinds the item form already draws (a string may carry an `enum` for a choice, and a whole number is a number with `multipleOf: 1`); date and duration follow when a job needs them. `POST /scheduling/jobs/{key}/run` takes an optional `arguments` body, which is checked against the schema by the same validation item fields use (a bridge to the graph module's `validate_attributes`, so the scheduling module never imports it; unknown names are refused), merged with the defaults and stored on the run (`job_runs.arguments`). A request is the same work as active work only when its arguments are equal, so two different requests are never merged. A handler receives the values only if it declares an `arguments` parameter, so the other handlers did not change.

A job can also be unsafe to start by hand except in one form: `run_now_requires` names input values a manual run must have, checked before anything is queued (`409` otherwise) and sent with the job so the page can say why. The retention purge uses it: it still deletes only on its schedule, and by hand it can only be a dry run. This refines the earlier rule that it "cannot be run by hand", which was a blanket `run_now_allowed=False`; scheduled runs are not affected.

A handler may return a `JobResult`: a sentence and a few labelled counts, bounded in size, stored on the run (`job_runs.result`) so the history can show what a run did. Without it a dry run would end in "succeeded" and nothing else. The purge reports "Would remove 12 items and 1 connection, deleted more than 7 days ago." (or "Removed ..." for a real run). Its age input uses 0 for the configured retention period, because a default read from settings at import time would be stale.

## A job is stale after a number of its own intervals (2026-12-22)

The status page warns when a scheduled job has not succeeded for too long (#341), in the same one-row-per-condition style as overdue, stuck and failing jobs (`scheduler:staleJobs`). A job opts in with `stale_after_intervals` on its `JobDefinition` (none by default). The window is a count of the job's own schedule intervals, measured from the gap between its two latest scheduled times, not a fixed number of days: administrators can change a schedule on the Scheduled tasks page, and a weekly backup must not be flagged every week because the rule assumed daily.

Only a success counts, by schedule or by hand. A job that has never succeeded counts from its oldest kept run, and one with no runs, no schedule or its schedule switched off is left alone, because a fresh install looks the same as a fault. Every rule stays warn-only, so none of them can make `/health/ready` unready.

An operator can switch any rule off with `MENAGERIST_SCHEDULER_DISABLED_HEALTH_RULES` (a CSV of `overdue`, `backlog`, `stuck`, `failing`, `stale`); a switched-off rule shows as passing, not missing, so the page keeps its shape. Rules contributed by other modules, and a per-job fail severity, are deliberately not built yet: nothing needs them, and a fail can pull the container out of a load balancer, which needs its own decision.

## A scan finds gaps in what a person collects (2026-12-22)

The background check for missing things across a whole collection (#1515) starts with gaps: a collection, director or author the person has several works of but not all. It only finds; nothing in their items changes.

- **It is a third kind of run** (`scan`) in the enrichment queue, so pause, cancel, throttling, a busy source's wait and picking up where it left off are the queue's own. Starting one (`POST /enrichment/findings/scan`) covers the person's matched items, oldest first, up to the run's limit. A scan has no matches to confirm, so it adds nothing to "Waiting for you"; its results are the gaps it recorded.
- **Hubs are named, not guessed.** For each matched record the scan reads the record's page, and for each _collection_ (TMDB), _director_ or _creator_ (TMDB) or _author_ (Open Library) it names, that hub's own page, which lists every work of the item's kind. Cast and other groups are not hubs: nobody collects every actor. Which groups count is a short list (`GAP_HUBS`) so another source is one line.
- **A gap needs at least two owned.** One film by a director with fifty says nothing about what the person collects. A work held as another edition of the same book counts as held, as on a record's page.
- **A finding is the hub and the kind of work**, not an item, so three films of one collection give one finding that each scan refreshes. A closed gap removes its finding. Sources show at most 20 of a group, so a full group with no stated total is shown as "of 20 or more".
- **Dismissing outlasts a scan.** A dismissed finding is refreshed but stays dismissed, and can be restored. No transaction is held while a source is asked.
- **Not backed up:** findings are found again by a scan, so like runs they are skipped; a restore loses what was dismissed.
- **Connections follow in the same scan.** For each person group of a matched record (a film's cast, directors, writers) the scan looks up which of the people are items the person has. When at least two are, and the item is not connected to all of them, it keeps a _connection_ finding: the item, and the owned people it lacks a connection to. It is the same table and the same dismiss and restore as a gap, keyed by the record and the group, with `item_id` naming the item. Connected is read from the graph in either direction, whatever the connection type. The scan only suggests; making the connection is the ordinary add-connection dialog on the item, because the type of connection (cast, director, friend) is the person's to choose, and a one-click Connect waits on #368, which captures roles.
- **Not yet:** a book and the film adapted from it, which none of the current sources state.

- **It runs on the schedule that already checks items.** `enrichment.check_linked` queues a scan beside each person's fill run, over their linked items, up to the run limit, skipping items a scan covered in the last six days, so a collection larger than a run is covered across passes. It follows the same instance schedule and the person's own "Check my items" switch, as it only reads sources as the fill check does. Findings arrive quietly: they are not counted as waiting, and "Since you were last here" says what is new.
- **"Since you were last here"** counts findings first found after the person's last visit (not ones a later scan merely refreshed), and links to the page. Findings are not counted as waiting, as nothing in them needs an answer.

## A search lists the best match first (2026-12-22)

A text search on the Items page used to come back in id order, so "film" showed _Telefilm_ before _Film_ (#1606). It is now ranked, and fuzzy matching (typos) follows as a lower tier.

- **A sort key that carries its text.** `{"by": "relevance", "q": "…"}` in the query engine, as `distance` carries its point; `dir` defaults to descending, and it is refused on a connection search. `GET /nodes` and its keyset are untouched: the Items page already moves to the search endpoint whenever there is a sort, so a search of three or more characters with no sort of its own is sent as a relevance sort.
- **The popup's scale, one reference.** Name is the text (100), starts with it (80), has a word that does (60), contains it (40); a description that contains it is 20; anything found another way (a field value, a connection) is 10. `score` in `shared_kernel/text.py` is the reference, and the popup's own ranking now imports it. The SQL is a `CASE` over `lower(immutable_unaccent(name))` and the in-memory adapter calls `score`; `shared/contracts/search-relevance.json` holds both to the same answers, accents, case and LIKE wildcards included.
- **A whole number, not a similarity.** The score is an integer so a paging cursor can carry it and compare it exactly; ties keep id order.
- **Only from three characters.** Every match must be scored before the first page can be cut, which on 100,000 items cost about 40 ms for a selective search and about 380 ms for a one-letter one that matches half of them (against under a millisecond unranked). Shorter text keeps the plain list.
- **Not a library.** A fuzzy library (rapidfuzz and the like) cannot reproduce Postgres's trigram `word_similarity`, so the in-memory adapter would disagree with the database; the fuzzy tier ports that algorithm and is held to the same contract. Postgres full-text search was rejected for this: it needs a stored column, stems words, has no typo tolerance and does not prefix-match the way a typing person expects.
- **Not yet:** collections (they list through `GET /nodes`), a favourite or in-collection bonus, ranking a description or field value by closeness.
- **It runs on the schedule that already checks items.** `enrichment.check_linked` queues a scan beside each person's fill run, over their linked items, up to the run limit, skipping items a scan covered in the last six days, so a collection larger than a run is covered across passes. It follows the same instance schedule and the person's own "Check my items" switch, as it only reads sources as the fill check does. Findings arrive quietly: they are not counted as waiting, and "Since you were last here" says what is new.
- **"Since you were last here"** counts findings first found after the person's last visit (not ones a later scan merely refreshed), and links to the page. Findings are not counted as waiting, as nothing in them needs an answer.

## A busy database is "try again", and the probes do not wait in the queue (2026-12-22)

- **A request that cannot get a connection answers 503 with `Retry-After`,** like a lost database. The pool timing out is an overload, not a fault, so it is in `DATABASE_OUTAGE_ERRORS` and logs one warning, not a traceback. Before this it was a bare 500, which the page showed as a crash.
- **A full pool is a `warn` in readiness, never a `fail`.** A proxy that probes readiness would otherwise take an instance out of rotation when it is busiest and put its load on the others.
- **The readiness checks have a connection of their own** (`get_probe_engine`: one connection, no overflow, a 5 second wait), so they report on the database and not on the queue of requests. It costs one connection per process beyond `connections_per_process`. `/api/health` (liveness) still touches no database, and is the path a proxy or container should probe.
- **A lookup asks four sources at a time** (`MAX_ASKED_TOGETHER`). Each source reads and writes the database as it answers, so asking every source and kind at once could fill the pool and hold up every other request.

## A text search finds a name despite a typo (2026-12-22)

"hobit" finds _The Hobbit_ (#1606). A name that is close to the text, without holding it, matches, and ranks below every name that does (tier 30, above a description's 20).

- **Names only, from four characters.** A description or field value is long text, where closeness means little, and under four characters there are too few trigrams to tell a typo from another word. Anything found by the exact rules is unchanged.
- **Postgres's own measure.** `word_similarity` of `pg_trgm`: the query's trigrams against the best run of the name's. The `<%` operator is served by the existing trigram index on the name, so the cost is one more branch of the same bitmap OR (about 60 ms at 100,000 items, against 11 ms for the exact match alone). A text search sets `pg_trgm.word_similarity_threshold` for its transaction, as it already turns JIT off, and the function then holds what the index finds to the bar for the query's length.
- **Two bars.** A short query shares its padded first trigrams with any name that starts alike ("cafe" and "Casablanca" reach 0.4), so under six characters a name must reach 0.6; from six, 0.4 ("futyre" and _Back to the Future_ are 0.43).
- **A number is never a typo.** Every number in the query must be a whole word of the name ("Episode 3" does not find "Episode 2", "Blade Runer 2049" does not find _Blade Runner 2077_), and a query with no letters is never fuzzy. A long shared start would otherwise make numbered names look alike.
- **The same in memory.** `is_fuzzy_match` in `shared_kernel/text.py` ports the measure (trigrams as `pg_trgm` makes them, then the best run of consecutive trigrams) and compares as whole fractions, so no float rounding disagrees with the database at a boundary. The relevance contract holds both to the same answers, and an integration test checks the port against `<%` over a list of pairs.
- **Everywhere an item's `q` is searched,** not only the ranked list: the plain list, its count and the search endpoint share one clause, so the numbers agree.
- **Names and labels everywhere,** not only items: collections (and the recently deleted ones), item types, connection types (the label and its reverse), saved fields and presets, and recently deleted items find a close name too. Their slug, description and type still need the exact text. `contains_any(q, ..., close=...)` and `matches_text(q, ..., close=...)` take the columns that allow a typo, with the same bars and number rule. The popup's sources fetch through those same lists, so its items, collections, types and presets find a close title, and it ranks one as a close match (`score(..., fuzzy=True)`). The kinds with their own filters (settings, users, tokens, jobs, backups) and the command palette's built-in actions still need the exact text.
- **A marker on the card.** A row no name, description, field value or connection holds the text of reads "Close match for “hobit”".
- **Not yet:** a typo in a description or a field value (#1615) and in connections (#1607).

## An export has no limit, and a file takes up to 50,000 items (2026-12-23)

Exporting items (#558) was held to the 500 of an example pack, and the ids rode in the address. A person asked to export everything they own, and a file that could not be imported again would break the round trip.

- **No limit on an export.** `ExportBundle` writes whatever it is asked for; the bundle it builds is sized to match.
- **A file takes up to 50,000 items and 100,000 connections** (`MAX_FILE_ITEMS`, `MAX_FILE_CONNECTIONS`), the most a spreadsheet import takes too, so an exported file imports again. Example packs keep 500 items and 2,000 connections. A bigger export can be written, but not read back whole.
- **`POST /bundles/export`, with the ids in the body.** A long list of ids does not fit in an address, and a proxy refuses it first. The route took query parameters and was a `GET`; it is a `POST` now, still under `transfer:bundle:read`, so read-only tokens can export.
- **A search is exported by its query, not by ids.** `item_query` takes the item search's own condition tree, so "export everything this list shows" is one request and the server finds the items (the browser never gathers them). The transfer module asks the graph for them through `GraphTarget.find_item_ids`, which the bridge in `entrypoints/api/shared/bridges/transfer_targets.py` implements with a new graph use case, `ListMatchingItemIds` (`graph:item:read`, the person's own items only). It pages the search internally, 500 a time, and returns only ids: no total, covers or computed values, which a search draws for cards. The ids join any `item_ids` and the items of any collections, once each.
- **Not yet:** the export reads each item on its own, so a very large export is slow.

## Changes to an item's pictures and files are kept as history (2026-12-23)

An item's history said nothing when a photo came or went (#1329). Pictures and files now write entries like any other change, in the same transaction.

- **Events, not contents.** An entry is `media.added`, `media.updated` or `media.removed`, with subject kind `media` and the asset's id as the subject, so a later undo (#1328) can find the file. Its changes are the per-field shape the rest of history uses: file name, type, size, SHA-256 and whether it is the cover. A rename or a cover change is an update; a new cover also records the old one losing it, and setting the cover it already is records nothing.
- **A port in media, written by a bridge.** Media cannot import graph, so `MediaRepos` has an optional `history` (an `ItemHistory` port with an in-memory twin). `entrypoints/api/shared/bridges/media_history.py` implements it over the same session as the media unit of work, so the entry commits or rolls back with the change. A file on a connection shows in both items' histories, as a connection's own entries do. A target that has gone is skipped.
- **Only the API wires it.** Housekeeping (thumbnails, orphan cleanup, purging an item's files, example packs, copying an item's pictures) records nothing: the item's own entries say what happened, and a purge removes the history with the item. Pictures kept from an enrichment or an import go through other units of work and are not recorded yet.
- **Counts ignore it.** "Since you were last here" counts item entries only, so files do not inflate it.
- **Keeping the file for an undo is the orphan window.** Detaching the last use of a file orphans it, and cleanup deletes it after `MENAGERIST_MEDIA_ORPHANED_TTL_HOURS` (72 by default). An undo within that window can restore it; after it the entry stays without a restore. Deleting an item for good removes its entries and files.

## Changes to item types and connection types are kept as history (2026-12-23)

A type's fields, wording and settings changed with no record of what they had been (#1330, split from #832). Types now write entries like items do, in the same transaction.

- **A subject kind of their own.** `node_type` and `edge_type`, with the type's id as the subject and no item ids, so an item's history never lists them. The kinds are `type.created`, `type.updated`, `type.deleted` and `type.purged`; stored as strings, so no migration. An entry belongs to the type's owner.
- **Per-field changes, with each field's whole definition.** A type's snapshot holds its wording, colour, parent, settings and one `fields.<key>` entry per field, so a field added or removed is an addition or a removal and a retitled or retyped one shows its old and new definitions. The same `changes_between` and `tracking` as items use.
- **One change that rewrites many items.** Promoting an item's own field to its type records the type's update under the run id of the item rows. Purging a field's values from every item of a type records `type.purged` (the field, as `key` or `key.sub_key`) beside the items' `system` rows under one run id.
- **Written where a type changes:** create, update (including a parent whose fields are rewritten by a parent change), delete, delete-unused, promoting a subtype's field to its parent, and the connection-type equivalents. A save that changes nothing records nothing.
- **Read with the type.** `GET /node-types/{id}/history` and `GET /edge-types/{id}/history` page newest first for whoever can read the type; a type nobody can see is a 404. Deleting a type for good (the expiry purge) removes its entries.
- **Not yet:** collections (membership and smart conditions) and settings, which live in other modules and need a port like the media one (#1330 stays open for them); types written by example packs, imports and enrichment, which use their own paths; and an undo.

## A job can ask for its health problem to fail readiness, if the operator allows it (2026-12-23)

Every job check was warn-only (#1578), so a backup that had not succeeded for days could never turn `/health/ready` unready. A failure can pull a container out of a load balancer, so it stays opt-in twice over.

- **A job names the rules.** `JobDefinition.fail_on` is a set of `HealthRule`s (now in `shared_kernel/jobs.py`, so a module can name them without importing scheduling) for which this job's problem is a failure, not a warning. None by default. The backup job asks for `stale`: a backup that has not succeeded for two of its own intervals is the one thing worth taking an instance out of rotation for.
- **The operator allows it.** `MENAGERIST_SCHEDULER_FAIL_ON_JOB_HEALTH` is off by default. While off, every row still warns, whatever a job asked for.
- **Per row.** The status page keeps one row per condition. A row fails only when a job with that problem asked for it (a lane's queue row, when a job waiting in that lane did); other rows, and other jobs in the same row, are unchanged. The assessment reports which rules were asked for (`escalated`), and the bridge to readiness applies the setting.
- **Not built.** Rules contributed by other modules and the timezone and watermark checks stay out, as before, since nothing needs them. Queue depth is covered by the backlog row, which already reports runs that have waited too long. #1578 stays open for those.

## A change to an item can be undone from its history, as a new change (2026-12-23)

An undo (#1328) puts an entry's old values back, and never rewrites history.

- **A new entry that names the one it undoes.** It is an ordinary `item.updated` entry with cause `undo` and `undoes` set to the entry's id (a nullable column, so the screen can tell an entry has been put back). Undoing an undo is allowed; it is just another change. An undo of a creation, deletion, connection or file is not offered here.
- **Per field, only while it still stands.** A field is put back only if the item still holds what that entry made it; a field that has changed again since is left alone and reported as `changed_since`. An added value is taken away, a removed one comes back. A value that no longer validates, or an item's own field schema that was never there, is reported and the rest is refused with it (`not_allowed`, `not_undoable`), never half applied.
- **Through the ordinary update.** `UndoItemChange` plans against the item as it is now, then calls `UpdateNode` with the item's version, so type, schema and tag rules still apply and a concurrent edit is a conflict, not an overwrite. Two transactions, not one, so a refusal cannot poison the first.
- **Who and what counts.** The same access as editing. A single-item undo is the person's own work (it moves "last edited" and is not news to them); an undo of a whole run is not, like any other bulk change.
- **Instead of a new kind.** The issue called for its own history row; the entry keeps the `updated` kind so it lists and counts like any change, and `cause` and `undoes` mark it.

**A whole bulk action is undone by its run id.** `POST /nodes/runs/{run_id}/undo` takes the entries that share a run (bulk tagging and bulk deletion write them) and undoes each as for a single entry, newest first, under a new run of its own so the undo can be undone. Each item is judged alone: a changed value is left, a refused item is listed, and neither stops the rest; a deleted item is brought back through the ordinary restore, recorded as an undo of the delete. Connection entries are undone too (below); anything else in a run is listed as not undoable. It does not yet replace the enrichment undo store: enrichment writes carry no run id today, and that store also removes the links a run made, which are not history entries.

**Connections are undone the same way.** One `EntryUndoer` serves a single undo and a run, and dispatches on the entry: a changed connection detail is put back per field through `UpdateEdge`; a removed connection comes back through `RestoreEdge` (which still refuses one whose item is gone, as a conflict naming the item to restore first); an added connection is taken away through `DeleteEdge`, if it is still there. Each carries the same `undo` cause and `undoes` marker. A connection's type is not editable, so only its details can be put back. A single undo is asked from either end's history; a conflict answers 409 and a refusal in a run is listed with the rest. The run response's flag for a restored item became `reversed`, since it now also covers a connection taken away. Pictures and files follow below.

**Files on an item are undone through a port.** The media module cannot import the graph, so the graph's `EntryUndoer` asks a `FileUndo` port, which a bridge in the entrypoints layer implements over the media module's own `UndoMediaChange`. That use case works through the ordinary file use cases (attach, detach, rename, set or clear the cover), whose commands now carry an `Origin` (cause, run, `undoes`) that the history recorder writes onto the entry. An added file is taken off; a removed one is put back by reclaiming the asset, which `AttachMedia` now allows for an orphaned asset, until the cleanup job removes it after its time limit (then it is reported as changed since); a rename or cover change is put back only while the file still holds what that entry made it. Undoing "became the cover" clears it but does not re-promote the file it replaced, which has its own entry. A file's entry now also keeps what it was on (`target_id`: the item or the connection), since `item_ids` names the two ends of a connection but not the connection, so files on connections are undone the same way. Entries written before that kept no target and are listed as not undoable.

**Changes to item types and connection types are undone per field, from the type's own history.** `POST /node-types/{id}/history/{entry}/undo` and the same for connection types run `UndoTypeChange`, which plans with the same rule as an item (a field is put back only while the type still holds what that entry made it) and then goes through `UpdateNodeType` or `UpdateEdgeType`, so their validation applies; the update is recorded with the `undo` cause and names the entry. Settable: a type's label, description, icon, colour, settings, each field (`fields.<key>`) and the required list, and for a connection type its reverse label, direction, holder and item-type limits. Not settable, and listed as not undoable: a parent (a move has its own clash and detach rules), a connection type's slug (a rename rewrites what names it), and the creation, deletion and purge of a type. The editor is closed after an undo, so it is not saved over what was just put back. A deleted type is restored separately, below.

**A deleted type comes back with the items that lost it.** Deleting an item type used to clear the type on its items without recording it, so a restored type could not have given them back. It now loads the items a page at a time and clears each through the ordinary item recording, under one run (cause `bulk`) that the type's deletion entry shares. `POST /node-types/{id}/restore` and `/edge-types/{id}/restore` run `UndoTypeDeletion`, which finds that run and undoes it as a bulk undo, with the type first (`RestoreNodeType` / `RestoreEdgeType`, refused if a live type has taken the slug or the parent is gone), then each item, so they can take the type again; an item changed since is listed and does not stop the rest. The restoring is recorded as a `type.created` entry with the `undo` cause and the entry it names, rather than a new kind. An item type's confirmed deletion offers Undo in its toast; a connection type cannot be deleted while in use, and keeps its existing five-second Undo.

**Applying a fill run records its writes under the run.** A fill run's writes to an item carry the enrichment run's id as `run_id` (cause `enrichment`), so the item's history offers "Undo the whole bulk action" for them and `UndoRun` puts back every item the run filled, where it has not changed since. The one-hour enrichment undo store and `UndoEnrichmentRun` are left as they are, beside this: they also remove the links and files a review made, which the history does not record, so replacing them waits until the history covers those. A single review applied by hand has no run and keeps its own undo.

**A collection's changes are recorded in the shared history.** The history store belongs to graph, and collections cannot import it, so collections gets a `CollectionHistory` port (record, read a page, purge) with an in-memory twin, and a bridge over the graph's history repository, as media has for an item's files. The entry is about subject `collection`, owned by the collection's owner and concerning no item, so only the owner's scope reads it. Create, update (old and new name, description, slug, smart definition and totals, nothing when nothing changed), delete, restore, and items added or removed (a count and the first 100 ids, not all of them) are recorded in the change's own unit of work; a favourite is the viewer's own and records nothing. Purging a collection forgets its entries. `GET /collections/{id}/history` reads them with the collection's own read permission and its own response, so the module needs no graph type. Earlier collections have no history until they change. Undo for collections is a later slice.

**Settings changes are recorded in the shared history, in two places.** Saving or resetting settings records one entry per request with each key's old and new value (a reset keeps the value it removed; nothing is recorded when nothing changed), in the change's own unit of work, through a `SettingsHistory` port and a bridge over the graph's history, as for collections. Instance settings are subject `instance_settings` with no owner and one fixed subject id, read with `settings:instance:read` and an unrestricted scope (`GET /settings/instance/history`). A person's own settings are subject `user_settings`, owned by that person and read through the own-account stance with their own scope (`GET /me/settings/history`), so an administrator's scope does not match them and no one else can read them. There is no secret to leave out: secrets are never tunable settings, so no value stored here is one; if one is ever made tunable it must be redacted here first. Settings are not undoable from the history, since the settings pages already offer Undo for the last change. No path deletes a person's content today, so no purge was added; one that does must remove their `user_settings` entries.

**Saved fields, field groups and saved lists are recorded in the shared history.** Creating, importing (cause `import`), changing and deleting a preset records an entry in the change's own unit of work, through a `PresetHistory` port and a bridge over the graph's history, as for collections. A change keeps each changed value's old and new form, including the whole `definition` and the `version` it bumps to. Entries are owned by the preset's owner, so only they read them (`GET /presets/{preset_id}/history`, `presets:preset:read`); a preset with no owner would read as shared. Purging a preset for good removes its entries. The history is shown in the Edit list dialog, the only place a saved preset is edited in the app; saved fields and groups have no editor, so their entries are readable through the API only.

**A type made along the way is recorded with why.** Naming an unknown item type on a new or existing item, or an unknown connection type when connecting, creates the type and records it as created, with the cause of the command that did so (an import says `import`). Types made by importing a file or installing an example pack carry cause `import`, and a field added to a type by enrichment carries `enrichment`. Restoring a backup writes types without history, as it does for items.

**Collections and saved fields can be put back from their history; settings cannot.** A collection's name, description and conditions, and the items added to or taken off a manual collection, are put back by `POST /collections/{id}/history/{entry}/undo`; a saved field's, group's or list's label, description and contents by `POST /presets/{id}/history/{entry}/undo`. As for items and types, an undo is a new change that names the one it puts back (cause `undo`), a field goes back only while it still holds what the entry made it, and the rest is listed as skipped. Putting contents back is a new version of the preset, not a return to the old number. A membership change is put back only when the entry kept every id (up to 100); a bigger one is refused. Creation, deletion, a collection's link name and totals are not undone here. Settings stay without undo, since each settings page already offers Undo on its last change. The planning (`plan_undo`, `Skipped`) moved to the shared kernel so those modules can use it without importing the graph.

## A field can identify the item (2026-12-24)

Two items can share a code and have different names, and a name can match something that is no duplicate (#1605).

- **A flag of its own, `identifies`,** on a single-line text field, switched on in the item type editor beside "Takes barcodes". `barcode` means "scans land here"; a catalogue number or a serial is not a barcode, and one flag would mean two things.
- **The lookup is the item search, not a new route.** The New item form and quick capture ask the existing item list for the chosen type with the typed value, and keep an item that holds exactly that value (ignoring case and spaces) in that field. It warns on the same line as the name warning, names the field that matched, and never blocks the save. Reading the 50 best matches finds an exact code among them.
- **A type with a barcode field and no identifier is asked about it:** the editor offers "Use it to spot duplicates" for the first barcode field. It is only an offer; nothing is switched on for the person.
- **Number fields are left out** (leading zeros, letters in codes). A URL field is not offered yet.

## An item's matches to sources are kept as history (2026-12-24)

The undo of an enrichment is kept in a short-lived store that forgets after an hour and covers only the last apply. Putting links in the history is the first step to retiring it (#1650).

- **A match is an entry about the item.** `link.added`, `link.updated` and `link.removed`, with subject kind `enrichment_link` and the link's id as the subject, listed in the item's own history. The entry keeps the whole link (record id, kind, the digests of what was applied, the entries given, where fields went) so a later step can put it back exactly. Added and removed entries also name the provider.
- **Written where the link changes,** in the same transaction: an apply, a fill run, a match made by id or by name, a hand-made link, an unlink, a take-back and the existing undo. A change that leaves the link as it was records nothing. Refreshing a source's picture does not, as it changes nothing the person decided.
- **Cause and run.** A hand-made link, unlink or take-back is an edit; a link the queue makes by itself is a system change, so it is news to the person; an apply is an enrichment, with its run's id when it is part of one; the existing undo is an undo.
- **Same bridge as files.** Enrichment cannot import graph, so `EnrichmentRepos` has an optional `history` (a `LinkHistory` port with an in-memory twin), implemented by `entrypoints/api/shared/bridges/link_history.py` over the same session.
- **Undone from the history, where the link is still as the entry left it.** The graph asks the enrichment module through a `LinkUndo` port, as it does for files. A made link is removed only if it still holds exactly what it was made with; a removed one is made again, with its id, unless the item has been matched to that source since or no longer exists; a change is put back value by value, and a value changed again since is left and reported. The undo is itself an entry that names the one it puts back, and a run's entries can be undone together with the run. What the person did since is theirs.
- **A review applied by hand is one group.** Its item write, its link entries and the pictures it kept carry a `group_id` (a new column on history entries, with an index), which `UndoRun` finds as it finds a `run_id`, so "Undo all" reverses them together. It is not the `run_id` because a run id makes a change news to the person and stops it counting as their own edit, and a review they applied themselves is neither. A fill run keeps its run id and has no group.
- **The short-lived store is gone (#1650).** `UndoReview`, the `/items/{id}/undo` route and the one-hour `undo_id` are removed, and an apply, an enrich-now and a take-back return the `group_id` of their history entries instead. The toast that follows keeps its Undo button and sends the group to `POST /nodes/runs/{id}/undo`, so it works for as long as the changes are in the history rather than for an hour, and leaves any change made since, where the old undo refused the whole item.
- **Kept: the link run's own undo.** `UndoEnrichmentRun` never used the store: it removes the links a finished link run made and marks the run undone, which the run's page shows. It stays until that page can undo through the history.

## What each list's search reads (2026-12-24)

`q` on a list kept to the one field it was first written for, so a person could see a thing and not find it (#1632). Each list was checked against what its rows show.

| List                                | Searched, exactly                                                           | Searched, a typo away (a name or label) |
| ----------------------------------- | --------------------------------------------------------------------------- | --------------------------------------- |
| Own sessions, devices, all sessions | user agent, platform, address (and username, display name for all sessions) | the device's name                       |
| Own API tokens                      | what each grants                                                            | name                                    |
| Scheduled jobs                      | job key, description                                                        | title                                   |
| Backups                             | app version                                                                 | label                                   |
| Stored imports                      |                                                                             | file name                               |
| Users                               | username, role                                                              | display name                            |
| Collections                         | description                                                                 | name                                    |
| Item types                          | slug, description                                                           | label                                   |
| Connection types                    | slug, description                                                           | label, reverse label                    |
| Saved fields                        | description                                                                 | label                                   |
| Items                               | description, text values                                                    | name                                    |
| Connections                         | type, the names of the items at each end, text values                       |                                         |

- **A name or label is found a typo away; every other field must hold the text.** One rule, `matches_text(q, *exact, close=names)`, so "backpu" finds the Backup job but "sweap" does not find `media.sweep`: a key, a slug or a description is not a name, and a loose match on them finds things that are not there.
- **Left out on purpose:** the status and failure text of a stored import (the list has a status filter), a collection's kind and a saved field's kind (each has its own filter), and a collection's slug (not shown).
- **Held to one contract.** `shared/contracts/list-search.json` gives rows and queries for the four lists that have an in-memory and a Postgres repository, and a backend test runs every case against both, so the two cannot answer differently. The lists that filter in Python (jobs, backups, imports, tokens, users, sessions) share the one `matches_text`, with a test each.
- **Descriptions and field values stay exact.** Matching them loosely is a separate question (#1615).

---

## A setting can be a number and a unit, and a storage warns against its own limit (2026-12-24)

Sizes in settings were bare numbers named by their unit (`max_upload_size` in bytes, `*_hours`), and the readiness page's low-space warning used a fixed 1 GiB (#1677).

- **One list of units, shared.** `shared/data/units.json` holds lists of units, each with a key, a label and a factor to the list's first unit. `shared_kernel/units.py` parses, normalises and converts; `field-types/units/units.ts` does the same on the page, and `shared/contracts/units.json` holds the cases both must pass. The list is data, so a new one (mass, duration) is a few lines. The first is `data_size` (B, KiB, MiB, GiB, TiB), binary because the status page already says GiB.
- **A `units` setting kind.** `DataSize` is a string setting with `x-menagerist` `kind: units` and `units: data_size`. It is kept as normalised text (`2gib` and `2 GiB` both become `2 GiB`) and read in code with `data_size_bytes`. The environment variable is the same text: `MENAGERIST_MEDIA_MIN_FREE_SPACE=2GiB`. A bare number, an unknown unit, a negative or an empty value is refused at start-up, naming the units. `0 B` is a limit that is off.
- **The page.** The settings widget is a number box and a native unit list, writing the same text. It is a core kind only (rank 0, like cron), so item types never offer it.
- **Limits per storage.** `media.min_free_space` and `backup.min_free_space` are admin settings, default 1 GiB. Media covers the avatars folder inside it; backup covers the staging folder. `StorageCheck` takes the limits from an async reader on every run, so a change on the page applies at once, while the 60-second probe cache stays. It still only warns.
- **Not done here.** Existing numeric settings are unchanged (#1679, #1680), and the item `quantity` field's own unit list is #1678.

---

## A quantity field can keep its own list of units (2026-12-24)

A quantity's unit was free text, so "180 g", "180g" and "180 grams" could not be compared (#1678). It builds on the unit lists of the size setting (#1677).

- **The field owns its list.** `x-menagerist.unitList` holds `{key, factor?}` entries and `properties.unit.enum` the keys, so the server's ordinary validation refuses another unit. The schema check allows 1 to 50 units with unique keys, only on a quantity. No list means free text, so nothing existing changes.
- **Shipped lists are templates, copied in.** The type editor's "Units" list starts a field from mass, length, volume, time, cooking or data size in `shared/data/units.json`, which the settings kind also reads. The field keeps its own copy, so a later edit to a shipped list never changes what an exported field or an installed pack means, and a person can add, remove or re-weigh units.
- **A factor is optional.** It is the unit's worth in the first unit, so values can be compared later. Cooking has none (a tsp is not a fixed number of grams), so it only labels, and `to_base` refuses a unit without one.
- **A stored unit outside the list is kept, and marked.** Changing a list never rewrites values. The item form shows the old unit as "(not in the list)", but the server refuses it on save, so the unit has to be changed the next time that item is edited. Adding a shipped list to a field adds only the units it lacks, and removing the first unit rebases the other factors so they still mean "worth in the first unit".
- **Moved onto lists:** the recipes pack's ingredient amounts and the recipe catalogue entry (cooking), and the recipe prep time and film runtime (time).
- **Not done here.** Converting between units in a search or a total (a quantity has no filters yet), and saving a list of your own as a reusable preset (a new preset kind through the catalogue and bundles) are follow-ups.

## The upload and reply limits read sizes (2026-12-24)

**Decision:** `MENAGERIST_MEDIA_MAX_UPLOAD_SIZE`, `MENAGERIST_BACKUP_MAX_UPLOAD_SIZE` and `MENAGERIST_HTTP_MAX_RESPONSE_BYTES` read `100 MiB` as written, through the `ByteLimit` type, and a plain number is still bytes, so no existing environment changes meaning.

**Shape:** the settings stay whole numbers of bytes once read, so no consumer changed; only the text is converted, with the same unit list as the data-size setting kind (binary units). The minimums (more than 0, 1024 for replies) still apply to the byte count.

**Not the same as the free-space limits:** those keep the size text and unit (`1 GiB`) because an administrator edits them on the settings page; these three are deployment-only, so there is nothing to show a unit select for.

## A unit list is a preset kind (2026-12-24)

**Decision:** `unit_list` joins `field`, `field_set` and `choice_list`. A person saves a quantity field's units as a list, uses it on another field, and exports and imports it in a bundle like any preset. The shipped lists (`shared/data/units.json`) are catalogue entries too, generated from that file so the two cannot drift.

**Copy, not link:** applying a list adds its units to the field's own (units the field already has are kept as they are), as a shipped list does. Unlike a saved choice list, a quantity field does not reference the preset, so editing or deleting it never changes items or types. Linking would need the unit enum filled in at read time, as choice lists do, for little gain.

**One rule:** the check for a list of units (1 to 50, trimmed unique keys, optional factor above 0) moved to `shared_kernel/units.py`, used by the quantity field's schema check and by the preset definition check.

**API:** `kind` was already free text, so only the catalogue's `EntrySection` enum gained a member (`unit_list`).

## A time setting is a number and a unit, and code reads a `timedelta` (2026-12-24)

**Decision:** an administrator's time settings are written with their unit (`24 h`, `2 days`), kept as that text, and read in code as a `timedelta`. This is the unit setting kind of "A setting can be a number and a unit" with a `duration` list (seconds, minutes, hours, days; base the second) in `shared/data/units.json`. It first covers the three settings an administrator can change: the data export lifetime and each enrichment source's cache lifetime.

**Why text, not seconds or ISO 8601:** text keeps the unit the person chose (`2 days` stays `2 days`), is one parser and one contract for the settings page, the environment and the stored value, and reads as written. Seconds lose the unit; `P2D` needs a second parser and nobody types it. Code gets the exact `timedelta` (`duration_of`, exact to the microsecond), so no caller counts hours or multiplies.

**Names:** the unit left the names. `backup.user_export_ttl_hours` is `backup.user_export_ttl` and `enrichment_<source>.cache_hours` is `enrichment_<source>.cache_ttl`. A migration renames the stored keys and turns a stored number into `<n> h`; downgrading turns the text back into hours, rounding up. The old environment variables are not read: the project is in alpha with one user (see "Alpha, no compat needed"), and a bare number under the new name is refused because the unit is the point.

**Limits:** a `within(low, high)` check on the time (a floor of 1 h for the export lifetime; 0 h to 30 days for a cache, and to 6 h for Discogs, whose terms say so). The limits appear in the setting's description, not in the reference's allowed column.

The 15 deployment-only settings that carried a unit in their name (sessions, devices, tokens, media, transfer, retention, outbound HTTP and the scheduler) read the same way: `MENAGERIST_IDENTITY_SESSION_TTL=7 days` replaces `..._SESSION_TTL_HOURS=168`. The old names are not read, so a deployment that sets one must rename it; a bare number under the new name is refused rather than guessed at. This is acceptable while the project is alpha with a single user.

## Prometheus metrics are off by default and read with a token (2026-12-25)

**Decision:** `GET /api/v1/system/metrics` serves Prometheus text. `MENAGERIST_API_METRICS_ENABLED` turns it on and is deployment only. The route is always registered, so the OpenAPI schema and the generated client have it either way; while the setting is off the use case answers 404 (`MetricsDisabledError`, a `NotFoundError`). The permission is checked first, so someone without it cannot tell whether metrics are on.

**Permission and token:** `system:metrics:read`, held by administrators. Monitoring cannot sign in, so a token may carry it: the first administrator-only permission in `TOKEN_GRANTABLE_PERMISSIONS` (`TOKEN_ONLY_ADMIN_PERMISSIONS`). A token still needs its owner to hold the permission, so a member's token never reads the metrics, and the token page offers it only to administrators. It is a preset of its own, **Metrics only**, and is not part of the two that read or write the collection (#1715): adding it to those under Advanced made tokens for monitoring that could read everything.

**What is exposed:** a small set with fixed labels (see [DEPLOYING.md](DEPLOYING.md#prometheus-metrics)). Nothing is labelled by person, item, item type or path, so the series count does not grow with the collection. Requests are labelled with the route pattern, and a path that matches no route is `unmatched`, so a scanner cannot add series. Totals, job runs, locks, the heartbeat and free space are read from the database and disk on each scrape (`SqlMetricsReader`, in the bridges because it reads several modules' tables); they are gauges because pruned job runs and cleared sign-in locks go down. Sign-in figures are the locks held now, the counts the Status page already shows, not an all-time failure count, which nothing stores.

**Requests across workers:** the web server runs several processes, so counts kept in one would show a fraction. `prometheus_client` multiprocess mode keeps each process's counts in a file in a shared directory and adds them on read. `menagerist serve` makes the directory (`MENAGERIST_API_METRICS_DIR`, alias `PROMETHEUS_MULTIPROC_DIR`, else a new `menagerist-metrics-` temporary folder) before Granian starts its workers, clears the client's `.db` files from it (only those, as it may be a shared mount) and removes a folder it made when it stops. The client reads only the one environment variable, so the setting is the Menagerist name and the client's is an alias, as `HTTP_PROXY` is. Instance figures use a separate registry, because custom collectors are not supported in multiprocess mode, and the two texts are joined. The directory is listed as the `metrics` storage area on the Status page while metrics are on (with a 1 MiB free-space minimum, as a memory-backed mount is small).

**Left out:** outbound request counts by source, which need a counter in the outbound HTTP layer; a follow-up if wanted.

**Changed later (#1781): requests out, and counts from every process.** The outbound client counts each call once (redirects included) as `menagerist_outbound_requests_total{service,status_class}` with a duration histogram. `service` comes from the fixed `OutboundService` list, never an address. Each adapter labels the client it is given with `OutboundHttp.for_service`, since it is the one that knows what it talks to; the wiring passes the plain client. A forgotten label still works and counts as `unlabelled`, so an architecture test requires every constructor taking an `OutboundHttp` to call `for_service` on it, and another that every service name is used.

The scheduler worker runs in its own container, often several of them, so the shared directory could never see its requests, and it only ever covered one web container. It is gone, with `MENAGERIST_API_METRICS_DIR` and the `metrics` storage area. Instead every process (each web worker and each scheduler worker) keeps its counts in memory and saves them as one JSON row in `process_metrics` every minute and once as it stops (`RecordProcessMetrics`, a `System` command); `GetMetrics` adds up the rows written in the last ten minutes. A process whose row is older than that is folded into a single `retired` row and deleted, under row locks (`SKIP LOCKED` for the stale rows, a locked `retired` row made empty on first use), so the summed counters never fall when a process restarts, which Prometheus would read as a reset, and the table stays at one row per running process plus one. Chosen over keeping the totals on the worker heartbeat row (liveness and metrics are different jobs) and over a volume shared by every container (process ids clash across containers, start-up clearing would wipe the others' files, and it cannot work when the worker runs on another machine). Cost: counts are up to a minute behind, a crash loses up to a minute, one small write a minute per process, and a `gauge` cannot be added up, so only counters and histograms are saved.

## Job health is read once for all jobs, and its rules read nothing (2026-12-25)

The scheduler rows of the Status page read the database for each job in turn: 44 queries and about 92 ms for 14 jobs, growing with every job, on the public readiness check too (#1578). It is now three queries for any number of jobs, and about 8 ms.

- **Facts first, then rules.** `AssessJobHealth` loads a `JobFacts` for every job, with one read each for the schedules, the recent runs and the run times. A rule is a function over those facts in `domain/job_health.py`, so adding one adds no query. A test pins the three queries for 2 and for 20 jobs.
- **Each job keeps its own window.** The runs are read to the longest window any job needs, then cut back per job. Without that, one job's long failure streak would bring another's old runs into view.
- **One reader per question, not per job.** `ScheduleSource.schedules_for` answers every key from one settings reader, for this check and the Scheduled tasks list. The scheduler tick still reads each job's schedule on its own, after any wait for another worker's lock: read up front, a schedule saved during that wait would be undone.
- **Most of the time was cron, not the database.** Finding the latest occurrence meant stepping forwards through the whole window, thousands of steps for a job that runs every few minutes. The end of the window is tried first. A search that starts inside a clock change can answer differently near its start, so a result close to it is not trusted.

## A module can add its own job health rules, which only warn (2026-12-25)

This finishes #341 and #1578, which waited for a rule that belongs to another module. The first is the backup module's: backups were switched off and the newest is over 30 days old. The stale check cannot see this, because it leaves a job alone while its schedule is off.

- **On the job, not in a second registry.** `JobDefinition.advice` holds functions that take a `JobSituation` (the time, the schedule in force, the last success) and return a sentence or nothing. The job registry already carries every definition, and the types are in `shared_kernel/jobs.py`, so a module never imports scheduling.
- **One row for all of them.** `scheduler:otherWarnings` counts and joins the sentences, so the page stays the same size. `other` in `MENAGERIST_SCHEDULER_DISABLED_HEALTH_RULES` switches the row off.
- **They only warn, and only administrators' reports run them.** A rule may read its module's own data (the backup rule lists the backup files, because a backup made from the Backups page or the command line is not a job run), so the public probe skips them. If they could fail readiness, the public answer and the report could disagree, so a job that lists `other` in `fail_on` is refused.
- **A rule cannot hold anything up.** The readiness checks share one database connection, so the rules run after it is released, each for three seconds at most. One that breaks or takes too long becomes a sentence naming the job, the error goes to the log, and the other rules still run.
- **An instance that never made a backup hears nothing.** It may be backed up some other way. Thirty days leaves room to pause backups on purpose. The automatic backup before an upgrade does not count either way. If the backup job has succeeded before but no backup is left, that is said at once.
- **The scheduler's clock is in the same row.** The schedule position never moves back, so after the server's clock was wrongly ahead no job starts until real time catches up, with nothing to say why. More than five minutes ahead is a warning.
- **Not built:** a queue-depth rule, since the queue rows already report runs that have waited too long.

## Exported items carry their pictures in a zip beside the plain file (2026-12-25)

A bundle file held items, connections and collections, so an item arrived without its cover, photos and files (#474). A zip now holds them too.

- **Three things in the zip.** `bundle.json` is the version 3 file, unchanged, so it still imports on its own and an older Menagerist can read it. `manifest.json` (`menagerist-bundle-files`, version 1) lists every file and what it is on: an item by its ref, or a connection by its place in the bundle, with its name, its set, whether it is the cover and any credit. `media/<sha256>` holds each original once, however many items use it. Thumbnails are not in it; an import makes its own.
- **By checksum, not by id.** Ids change on import, and a checksum both names the file and proves it.
- **Nothing in a zip is trusted.** Only the names an export writes are allowed, each once, so none can leave its folder. The unpacked size is limited before anything is unpacked, as is what attaching the files will store, since each attachment gets its own copy. A zip's listing and its two JSON files are read in bounded parts, whatever size they claim. The manifest must list exactly the files that are there. Every file is read through and checked before the first item is added, so a damaged zip adds nothing.
- **A picture is attached as an upload.** It goes through media's own `UploadAndAttachMedia` as the person, so its type is read from its bytes, its size is held to the instance's limit, it gets thumbnails, and it loses its position if the person has asked for that. One that is refused, or cannot be saved, is named in the result and its item is kept: failing the import by then would invite running it again, which adds everything twice.
- **The stored upload of a CSV, with a `kind`.** The file goes to `POST /imports/items` once, its `Content-Type` says what it is, and it waits for the same worker job, in the same turns. A plain JSON file goes this way from the Items page too: importing it in one request meant that a lost answer could lead to everything being added twice. `POST /bundles/import` stays for scripts and saved fields.
- **2 GiB at most,** for the upload and for what it unpacks to (`MENAGERIST_TRANSFER_MAX_FILE_SIZE`).
- **An export asks only when there is something to ask.** `POST /bundles/export/archive/plan` counts the files first. With none, the plain file is saved at once, as before; otherwise a dialog offers the zip, with its size, or the details alone.
- **The zip is made as it is sent,** so nothing is stored and little is held in memory. Everything that can be refused (someone else's id, or more than one zip may hold) is refused before the first byte, by the same limits the import applies. Each original is copied while its checksum is taken, and the copy is what is sent: what is stored is trusted over what was recorded, and a change made meanwhile cannot come between the two, because the zip must agree with itself to be imported. An original whose bytes are missing is left out and logged.
- **Photos leave without the place they were taken** unless the person ticks to keep it, because the file is made to be passed on. A photo is known by its bytes as well as its type, since one sent under the wrong type is kept as plain data. Only the copy in the zip changes.

## A CSV can bring its pictures in a zip (2026-12-25)

A spreadsheet could name its pictures but not bring them (#554, #236). A person can now zip the CSV with its pictures, in any folders, and upload that.

- **The zip says which it is.** An export and a CSV with pictures are both `application/zip`, so after storing one the server looks at the names: one with a CSV and no `manifest.json` gets the kind `csv_zip`, which the answer carries. It then goes the way of a CSV: match the columns, preview, run.
- **Two more targets for a column, and the type's own picture fields.** `$cover` takes one name, which has to be a picture, `$files` one or several, split like any list. A field's key cannot hold a `$`, so neither can clash with one. The whole cell is tried as a name first, since a file name may hold the separator.
- **Names are looked up, never followed.** Unlike an export, the zip is the person's own, so any name is allowed, and none is ever used as a path. A name matches without its case or folders, and however its accents are stored. When two files share one, the cell needs the folder too, or the exact case when only that differs: guessing would put the wrong picture on an item. The other checks are the same as for an export (see "Exported items carry their pictures in a zip beside the plain file"): sizes, packing, bounded reads, and every named file read through before the first item is added.
- **A missing picture does not stop the import,** though a bad value does. The value would be lost unnoticed; a picture can be added later, and is listed both in the preview and in the result.
- **Importing again adds only new files.** With a key column, a file already on the item is skipped, by its checksum. Removing a photo's position changes that but not the size, so a file of the same size is compared again with its position taken out. An item that has a cover keeps it, and a different one named by the file is added beside it; one without is given the file it already has.
- **An import that was interrupted is only offered again with a key column.** Items are committed one at a time, so without one the first part would be added twice. This now holds for a plain CSV too.

**Not in this slice:** pictures from web addresses, which need rules on where the server may connect. A cell with one is reported like a missing file.

## An import can be undone from its history entries (2026-12-25)

A bad import had to be tidied up by hand (#237). Everything an import does now names the import, and one use case takes it back.

- **The import's id is the run id.** Each history entry an import writes (types, items, updates, deletions, connections, files and collections) carries it as `run_id`, with cause `import`. No second ledger is kept, unlike example packs: the history already holds what each thing was made as, so it can say whether it has changed.
- **Imported files and collections are recorded.** They went through units of work without a recorder, so an item's history did not show a picture an import brought. Example packs still record neither, as they keep a ledger of their own.
- **Look first, then take back.** `UndoImport` decides what stays before it removes anything. An item stays if it no longer holds exactly what the import gave it, or has a connection, file or manual collection that is not the import's. An item that stays keeps the pictures the import gave it, and its connections to items that also stay.
- **What goes can come back.** Items go to Recently deleted, and connections and collections are soft-deleted. An item takes its pictures with it, still attached: a detached file is loose, and clean-up deletes it after three days. Only a file put on an item the person already had is taken off.
- **A type goes only if nothing at all has it,** live or in Recently deleted, as an item cannot be restored without its type. So a type usually stays when the import added items of it, and is reported as needed. One that goes is deleted under a run of its own, because restoring a type undoes the run that deleted it.
- **Values go back one field at a time,** by the same rule as any other undo: only where the item still holds the import's value.
- **The result is read from how things stand afterwards,** not from what each step reported, so an undo that was interrupted can be run again and gives the same answer.
- **Not through the bulk undo route.** `POST /nodes/runs/{id}/undo` refuses an import's run: it can be 50,000 rows, too long for one request, and the bulk undo has none of these rules.
- **Left as they are:** saved fields an import brought, which are not tied to a run and are reused by the next import of the same file.
- **It waits in the import queue.** `POST /imports/items/{id}/undo` marks the import `undo_queued` and asks for the same job. An import and its undo can then never run at once, people still take turns, and progress is reported the same way. An undo that fails puts the import back as it was, with the reason; one the worker was stopped in the middle of is taken up again by itself, three times at most, so that one it cannot get through does not hold up everyone's.
- **The import forgets what it took back.** With a key column, an import remembers which item each row became. Undoing removes that link for an item that has gone, or a corrected file would leave the row out as "You deleted this after importing it". A field that got its old value back gets its old digest too, or the next import would take it for the person's own edit. A row it had restored after the person deleted it goes back to being one they deleted. A hand-made item the import only matched stays linked.
- **A finished import's record is kept as long as deleted items are** (`MENAGERIST_RETENTION_DELETED_TTL`), not for a day, so there is something to undo from. The uploaded file still goes when the import ends. A bundle or CSV imported before this has no entries that name it, so no undo is offered.

## The connections map is read in one request, a step at a time (2026-12-26)

The connections map (#752) needs every item around one, whatever the connection's type or direction, and the connections among them. Listing one item's connections at a time would take a request for each item.

- **`POST /nodes/connections`** answers with items and connections. With `start`, it goes up to three steps from it; without, it shows what a filter finds.
- **With neither, everything (2026-12-26).** This was refused at first, since a whole library is a tangle, but having to search before seeing anything was worse. It takes the 500 most connected items, which are the ones a map says most about, and the page says that it did.
- **A step at a time, not a recursive query.** Each step asks for the items one connection from the last ones, without those already found, and only as many as there is room for. So what is left out at the limit is always the furthest away, and one very connected item cannot make the database walk thousands of routes. The existing `reach` follows one connection type one way, to any depth, which is a different question.
- **The filter decides what may be shown, and gone through.** An item it leaves out ends that branch, or the map would show two items with nothing between them. The start is always shown.
- **At most 500 items and 2,000 connections,** with `truncated` when there were more. The connections that lead from the start to each item are kept first, so that every item drawn is joined to something.
- **Each item says how many connections it has in all,** counted live to live, so a dot can be sized by it and can say that there is more to see than is drawn.

**Drawn by us on a canvas, laid out by `d3-force` (2026-12-26).** `force-graph` would have drawn it too, but brings 15 packages and would still need restyling for the theme; `sigma` and `cytoscape` are made for far bigger graphs. `d3-force` and `d3-zoom` (ISC) are small, and with the drawing the page is 27 kB compressed. With 500 items on a CPU slowed six times, no frame took more than 100 ms (183 ms with an icon drawn in every dot, which is off to begin with), so the layout stays on the page's own thread; it takes fewer steps for a crowd, so that it settles in reasonable time.

## A saved view is not a collection (2026-12-26)

A map, connections map or timeline can be kept by name (#1730). It looks much like a smart collection, which also has a name, a slug and a saved search, so making it one was considered.

- **They answer different questions.** A collection says which items; a view says how to look at them. "Two steps out from Ridley Scott" and "everything, by where it is" are not sets of items a collection could hold, and one set can have several views.
- **So it is a module of its own,** not another kind of collection. Everything that lists collections (pickers, Home, "In collection", adding items) would have had to leave views out. A view follows a collection through the filter's "In collection".
- **What is the same is shared:** the slug rules and the limits on a stored search moved to the shared kernel, and the filter is checked by the same graph use case.
- **One kind of thing for every page of Explore.** The timeline is a third `kind` with its own settings, not a second way of saving.
- **The setup is replaced whole.** A page always knows all of it, so there is nothing to merge, and a setting that was cleared stays cleared.
- **It is read leniently.** A personal backup is a file anyone can edit, so a setup that makes no sense reads as an empty view with a warning, and settings this version does not know are left out. One bad row must not fail the list.
- **Tokens** can read and write views, but not purge them, as with collections.
- **Not kept:** where dots were dragged to, since the layout is worked out afresh each time, and a history of changes.

## A timeline reads dates where they are (2026-12-26)

A timeline (#123) shows when things happened: a poster gaining its signatures, or everything by when it was released. Dates are on items, in the columns of their tables, and on connections ("signed on").

- **Events and a summary, not a few of each period.** `POST /nodes/timeline` lists every date in order, a page at a time; `/summary` counts them by decade, year or month, for a chart to jump by. Sending the first few of each period, as the map does for squares, would hide the rest of a busy year.
- **One item's timeline is the same read with `about`:** its own dates and its connections'. The dates of the items it is connected to are only added when asked for (`connected`), and only through a connection with none of its own: a gig dates "Attended", but a poster's printing does not date its signature. It is asked for by the person, per item type, as nothing in the data tells a gig someone attended from the birthday of a film's director.
- **What goes under an event comes with it (#1742).** The fields are the ones the type already highlights on cards and connection rows, so there is no second list to keep. What the item is connected to comes only in the ways asked for, three items of each with how many there are, in one read for the page. A date on a connection has none: it joins two items, so where something was signed is a field of it, or the signature is an item of its own.
- **A connection counts with a matching item at either end,** once, and comes with both.
- **As exact as it was written.** A year sorts before its months, and in a summary by month is counted as the year. Nothing is put in a month it does not name.
- **No table of dates.** Places have one, but a place can be told by its shape; whether "1984" is a date is for its type to say, so a table would have to be made again whenever a type changed. With 20,000 items, 60,000 connections and 120,000 dates a page takes about 0.2 seconds, and one item's 8 ms. A search by text that matches nearly everything takes 0.7.
- **Planned for its values every time.** Postgres keeps a plan for a statement it has seen often, made without its values. For the first version of this query that plan took 55 seconds in place of half of one, from the sixth time on. The items at the ends of a connection are now joined by id, which no plan does badly, and the reads ask for a plan of their own (`plan_cache_mode`).

## Timeline lanes are groups of items (2026-12-27)

A timeline can be split into lanes (#143): one per person who signed, artist seen, venue, item type, tag or value of a field. A lane is a group as totals already have them (`group_by`), so lanes are by whatever totals can split by, read by the same SQL and in-memory code.

- **An event is in the lanes of what it is about.** An item's own date is in that item's lanes, so a poster's printing is under each person who signed it. A connection's date is in the lanes of the items at both its ends, except a connection of the kind the lanes follow: a signature is under the person who signed, not under everyone else who signed the same poster. An event in no lane is in the lane with no key ("No signer").
- **Lanes are said, not laid out.** Each event lists its lanes, and `POST /nodes/timeline/lanes` counts each lane's events with its first and last date, the busiest first. Which lanes get a column, in what order and how the rest are shown is the page's to choose and a saved view's to keep.
- **Keeping some lanes' events** (`only`, `beyond`) serves one lane at a time on a phone and the "Everything else" lane, which keeps what the chosen lanes leave over. It applies to the events and the summary, not to the items with no date.
- **Computed fields do not name lanes,** as they do not name groups; lanes by a worked-out value are left for later.
- **Timed** with 20,000 items, 2,000 people and 60,000 signatures: a page with its lanes takes 0.4 seconds (0.3 without), one lane's page 0.6, Everything else 0.75, and counting every lane 1.2. The kept events are joined to, not looked up one by one: looking up "every lane but these eight" took 221 seconds. Along time, the bands shown (up to 14) are counted by month in one query that works out the lanes' members once, as a materialised CTE every band reads: 0.9 seconds for 14, against 0.6 for one lane's summary.

## Saved column mappings for CSV imports (2026-12-27)

**Decision:** A person keeps a CSV import's matching under a name for one item type (#557): where each column goes, the connected columns, the list separator, the date order and the field that recognises rows (`SavedMapping`, table `saved_mappings`, `/imports/mappings`). `GET /imports/items/{file_id}/mappings` says how well each of the person's mappings fits an uploaded file, optionally for one item type. A full fit means the file has every column it names, the type still has every field it fills, every connection type it uses still exists and its key can still be read. A partial fit is one where the file has only some of those columns. A mapping that shares no column with the file is not listed.

**Choices that are not obvious:**

- Columns are kept by their header text, not position, so a re-ordered export still fits. A column not imported is not saved, so a later file without it still fits fully.
- Names are unique per person and item type, ignoring case and spacing. Saving under a name already used replaces that mapping after the page says so; it is not a separate overwrite step.
- Fit is worked out on the server, which already reads the file and knows the type's fields, so the page does not fetch every mapping and compare. What is gone (a field, a kept detail whose name is now a field, a connection type renamed or deleted) is named by kind (`gone_fields`, `gone_details`, `gone_connections`, as a field key and a connection type can share a name), and the page leaves those columns to be matched again rather than refusing the mapping.
- Fitting reads the whole file, so it shares the imports rate limit; the page asks once per file and narrows that answer to the chosen type.
- The import page uploads a CSV as soon as it is chosen when the person has any saved mapping. If the mappings of exactly one item type fit fully, that type is chosen and the page says why. On the matching step a full fit is applied at once and can be changed or turned off; a partial fit is only offered.
- Deleting a mapping is a hard delete held back for the 5-second Undo window (§14), so mappings need no Recently deleted. Backups carry them as an owned table.

**Rationale:** #557 asks that a regular export, such as Discogs or a spreadsheet kept up by hand, be matched once rather than at every import. Most of the work is in the first match: kept details, connections and the key column.

## An enrich run writes at once, only where the item is linked (2026-12-28)

**Decision.** A run can be of kind `enrich` (#1792), started from **Enrich all {Type} items** on Items or **Enrich** on the selection bar. For each item it does what the item's Enrich button does, through `EnrichNow`, but links nothing first (`link=False`): an item with no link is left alone and counted (`unlinked`), and its result says "not linked yet". A linked item's empty fields are filled at once from its linked sources, each record fetched from its source, not taken from the link's stored copy. Fields a source holds another value for are named on the result (`differs`) and put the item under "Needs you", for the review on the item; a value the person changed from what a source gave, or a list a source only has more entries for, is not, or every run would raise it again. A linked source that is busy or down puts the item under "Needs you" too, so it is tried again rather than counted as having nothing to fill. The writes carry the enrichment run's id as `run_id`, as an applied fill run's do, so the run's own undo (`POST /enrichment/runs/{id}/undo`) puts the whole run back through the items' run undo, over a bridge, and answers how many items it `restored`; any client that undoes the run puts its values back, not only the run page.

**Why.** A fill run asks first because it links first, and a link it made by itself is worth a look before its values are written. An enrich run makes no links: it fills what a person's own links already vouch for, as Enrich does item by item, and one Undo for the run keeps that safe at scale. Linking stays the link run's work, so the two are not one button doing two things.

**Not done.** Covers (`cover=False`): a cover stays a per-item choice, as for a fill run.

## Sources that agree on an item link it (2026-12-28)

**Decision.** Linking on its own (`AutoLinkItem`, which a link run and Enrich use) goes by shared ids first, as before. Then, for each source it is still not matched to, bar those the ids left to choose or that failed, the item's name is searched (`link_by_agreement`, #1782). When two or more sources each find exactly one result, named as the item (ignoring case, accents and punctuation), that result's record is read for every id it states, and results sharing an id are joined. If they form exactly one group, they agree on who this is (`agreeing` in `name_match.py`): two pairs naming two people agree on nothing. The item is linked at each of them, with history recorded as for any link made on its own. A result stating an id that contradicts one the item's matches or fields hold, or another agreeing result's in the same scheme, stops the agreement. A record the person ruled out is never counted, and if one of the agreeing sources is linked or one of the records ruled out while the sources are asked, nothing is linked. A source that is busy or down is reported and waited for, as in the rest of a link run, and a failure here never loses the links already made by id. The run keeps why, as `because` on the link ("TMDB and Wikidata agree: IMDb nm0001687"), and the run page shows it, so these links are reviewed and undone like any other a run made.

**Why.** A lone result with the item's name may be a namesake, so a name alone never links (the year rule in `certain_by_name` is Enrich's only exception). Two independent sources each finding one record of that name, and those records naming the same IMDb or VIAF entry, is the evidence a person would look for before pressing Link.

**Overnight.** The scheduled check already queues a fill run over each person's items, unlinked ones of types with sources included, and every item a fill run works is linked first through `AutoLinkItem`. So each pass applies this rule too, within `MAX_RUN_ITEMS` a person, leaving items checked in the last six days, and pausing on a busy source.

**Possible matches.** Where a name finds several records, nothing is linked, but a record sharing an id with one another source offers says so ("Wikidata agrees: IMDb nm0000005") and comes first in its source's list (`concurring` in `name_match.py`). Two records that contradict each other in a scheme do not back each other, and a record at the same source never counts. The person still judges each.

## The scheduled check can fill in empty fields by itself (2026-12-28)

**Decision.** A person can turn on **Fill in empty fields on the scheduled check** in Preferences (`enrichment.scheduled_fill`, a user setting, off by default; #1791). Each pass then queues them an `enrich` run over their linked items that are due, instead of a fill run: their empty fields are written at once, as Enrich does, and a value that differs from one the item has is listed for them, never written. Each item is linked first, as in a fill run, so a source that has come to agree on it is filled from too, and a busy source is waited for and asked again before the item is left for them. Their unlinked items stay in a fill run, so they are still linked where that is certain. The two runs share the one `MAX_RUN_ITEMS` a person has a pass, the enrich run first, so the sources are asked no more for them than before. An item a scheduled enrich run covered counts as checked as much as one a fill run did, so the six-day window holds for both; an enrich run started by hand does not, since it leaves unlinked items alone. The run is marked scheduled, and its writes carry its id, so it is undone whole from the Sources page or item by item from history. "Since you were last here" names each such run that wrote something and stands ("Filled in 12 details on 8 items overnight"), linking it; the run counts the fields it wrote (`fields_written`).

**Why.** A fact a source gains later, such as a death date, otherwise waits for the person to open the run and press Fill in, while Enrich on the item writes it at once. Empty fields only, and one run a night with Undo, keep it as safe as pressing Enrich.

**Not done.** Choosing item types: it applies to every type with sources, or none.

## One review for one source or all of them (2026-12-28)

**Decision.** Filling in an item from one source opens the combined review, limited to that source: `POST /enrichment/items/{id}/comparison` and its `apply` take `providers`, and `records` names a record chosen but not linked yet, which the apply then links. The one-source review (`POST /items/{id}/review` and `/apply`, `ReviewItem`, `ApplyReview` and their dialog) is gone (#1795). The review shows the item's fields any source has something for; **All source fields** lists every field the sources have, placed or not, each with where it goes and why when that is not the same name (`placed` beside `unmapped`, with `basis`), so any can be sent elsewhere.

**Why.** The two reviews did one job twice, with two sets of routes, use cases and screens to keep in step. A field per row of the item reads the same for one source as for several, and the list of source fields keeps what the one-source review offered: moving a field that already has a place.

## Every route has a caller in the app, or a reason it has none (2026-12-28)

**Decision.** `frontend/tests/api-callers.test.ts` fails a route that the app never calls unless it is pinned with the reason, keyed by client function name (#1795). The routes #1795 left without a caller got one rather than going: connection types now delete at once and **Undo** calls `POST /edge-types/{id}/restore`, as item types do; Backups has **Clear out old backups**, which shows what `POST /backups/prune` would delete (`dry_run`) and then deletes with that answer's `ETag` as `If-Match`, so nothing is deleted (412) if a backup made in between changed what would go; and an empty account's home page offers **Or bring in a Menagerist export**. That offer asks `GET /me/import` first, which applies the import's own emptiness check (no item, type, collection, saved view or mapping of the account's own), because having no items is not enough.

**Why.** A route nothing calls is untested from the app's side and easy to break unseen. The emptiness check is the import's, through `UserDatabaseRestorer.has_content`, so the offer and the import cannot disagree; it is not on `/auth/status` (public, for the whole server) or `/me` (read on every page).

**Not done.** Progress while an export is brought in: the dialog shows a spinner, as the import reports no progress the app can read.

## An item's match keeps what its source last gave (2026-12-28)

**Decision.** Each `EnrichmentLink` keeps the record its source last gave (`kept`, an `EnrichedRecord` with the time the source was asked, `read_at`), so what an item's sources know can be shown without asking them (#1786). It is written by the commands that already fetch the record (linking, by hand or automatically, applying, a fill run, refreshing pictures), never by opening an item; a copy from the source cache keeps the time it was first read, so it never looks newer than it is, and an older copy never replaces a newer one. It is not part of a link's history: undoing an apply leaves it as it is. A source whose terms do not let its values be kept (`ProviderInfo.storage_allowed`) keeps nothing, and one with a limit (`keep_values_for`) loses what is older than that: the nightly job `enrichment.forget_expired` forgets them on everyone's links, in one update per source on `kept_read_at`. Values a person applies are not kept records: they become the item's own fields, the person's data, and nothing forgets them (the accepted risk in "TMDB is the second enrichment source" stands).

**Why.** The source cache is shared, short-lived and cleared on every upgrade, so it cannot stand in for what an item's sources said; asking every linked source on opening an item would be slow, use up their allowances and fail when one is down. TMDB's terms (1.C) forbid caching "any information" for longer than six months, so TMDB's kept records go after 180 days; the next read fills them in again. The kept record travels in backups and personal exports with the link, which the forgetting job and the terms check keep within each source's terms.

**Reading it.** `POST /enrichment/items/{id}/comparison` and `comparison/apply` take `kept: true` rather than a route of their own: the review then reads each match's kept record and asks no source, so **Add** writes what the panel showed. A source with nothing kept, or with a record kept longer than its terms allow, is `not_yet_read` (the expiry is checked on reading too, not only by the nightly job), and every source carries `read_at`. `kept` cannot be sent with `records`, as only a match's own record is kept. Refreshing is `POST /enrichment/items/{id}/links/refresh` (formerly `pictures/refresh`, which only filled in missing pictures): with `fresh: true` it reads every match asked for (`providers`) from its source now, past the source cache, and says which sources were read and which failed; the item page's opening call sends `{}` and still reads only matches with no picture, through the cache. Only the caching wrapper can ask afresh (`AsksAfresh`); a source without it is simply asked.

**Showing it.** **From your sources** sits under Sources on an item page, folded away by default (the open state is remembered per device). It reads `comparison` with `kept: true` as it mounts, so it asks no source. Each linked source has a card saying when it was read, as relative time with the exact time on hover, and its own **Refresh**; **Refresh all** refreshes every linked source. A refresh that fails leaves the older values and says why on the card. Below come the item's fields the sources give, with **Add** where they agree or only one gives it, **Use** beside each value where they differ, **Replace** where the item has a value already, and **Add as a field** for a value that goes to no field; what the item already has is greyed out and listed last. Each add goes through `comparison/apply` with `kept: true`, so it is recorded and can be undone. It can be turned off per item type (`settings.sources_panel`, inherited like the other type settings, on by default) and per person (`enrichment.sources_panel` in Preferences); the page waits for the item's type before showing it, so a type that turns it off is never overtaken by the default.

## DigiKey is the parts source, on the operator's own application (2026-12-29)

**Decision:** DigiKey (Product Information v4) is the first source for electronic parts (#1624), with one kind, `part`. Each server's administrator creates their own DigiKey application and gives its client ID and secret; the server gets a token with them (client credentials, ten minutes) and renews it. A part is DigiKey's own part number (`497-1575-5-ND`), since a maker's part number can belong to more than one maker (three make an LM317T); a search puts DigiKey's exact matches first. A part's fields are its maker's part number, maker, descriptions, category, status, datasheet and product page, then each of its parameters under DigiKey's name for it (`Package / Case` as `package_case`), a dash meaning none. A new `mpn` id is read from an item's field called part number or MPN, and only finds DigiKey's exact matches for the person to choose: no record gives it, so it never makes two records the same part, and DigiKey sets `finds_for_certain=False`, so automatic linking offers even its one exact match to choose rather than linking it. Each reply says what is left of DigiKey's minute and daily allowances; once either is used up the source is left alone until it renews (`ReportsAllowance`), and lookups default to one a second. The country site and language are deployment settings.

**Why:** of the parts sources checked (comments on #1624), DigiKey alone offers a free key with a usable allowance (120 a minute, 1,000 a day) and does not forbid keeping its data outright. Nexar's free plan is 100 parts for its lifetime and keeps nothing past 24 hours; Mouser's and Farnell's terms forbid storing any of it and approve only applications that sell their parts. Binner, the parts inventory, works the same way: each user brings their own supplier keys.

**Tradeoffs:** DigiKey's terms cover a public website or a tool for buying from DigiKey, and forbid creating your own database from its data. So DigiKey sets `storage_allowed=False` and its pictures are not saveable. A source's terms limit what Menagerist keeps by itself, not what a person chooses to copy in: nothing DigiKey gives is kept on a match, so it is not shown in **From your sources**, and its photos are never saved on their own (filling an item's cover, a review's pictures). A person may still apply its values in a review, as copying them by hand would, and keep one of its photos from an item's pictures after a warning that its terms do not allow saving, as downloading and uploading it would. The same holds for any source whose pictures are not saveable. Values a person applies become the item's own fields, as with TMDB ("TMDB is the second enrichment source"); the operator accepts DigiKey's terms with their own application, and the setting says that the terms apply. Prices, stock and barcodes are not read yet. Its sandbox is not used: it needs a separate application and its data "may not match the request", so the tests use replies recorded from the real API. Its logo beside its credit (`credit-logos/digikey.svg`) is [DigiKey logo.svg](https://commons.wikimedia.org/wiki/File:DigiKey_logo.svg) from Wikimedia Commons, unaltered: Commons marks it public domain as a text logo, and a trademark, so it only names the source.

## A link field's file can be kept as one of the item's files (2026-12-29)

**Decision:** an item's link field whose address ends in a file (`.pdf`, `.jpg`, `.zip` and so on) offers **Save a copy**, which keeps the file in the item's Files (`POST /media/attachments/fetch`). The request names the item and the field, never the address: the server reads the address from the item, so it fetches only what the person already holds, through the outbound client, which reaches the public internet alone. The file's type is told from its first bytes with the sniffer uploads use, never from its address or the type the server claims; a page or anything else that is no known file type is refused ("That address is a web page, not a file."), and the upload size limit and checks apply as to any upload. It is named after the item and the field (`NE555P Datasheet.pdf`). It works for any link field, never by its name or the source that gave it.

**Why:** a datasheet, a manual or a game's guide is often only a link, and links break. Keeping a copy is what a person would do by downloading and uploading it, so it is offered beside the link rather than done automatically.

**Tradeoffs:** a link whose path does not end in a file type is not offered a copy, though it may lead to one; offering it everywhere would mostly lead to "is a web page". The route is its own action beside the multipart upload rather than a widening of it, because one takes a file and the other a field to read one from.

## Catalogue entries can ship smart collections; loans are one (2026-12-30)

**Decision:** a catalogue entry that installs types may also ship smart collections (`collections`: a name, a description and a rule each), installed through the same bundle pipeline as everything else (#242). A collection is always smart, as an entry holds no items, and its rule must be one a bundle can carry. A shipped test checks each rule parses and names only fields the entry's own types have. Connection types in an entry may now carry fields (`attributesSchema`), as item types already could. Installing is still idempotent: a collection whose name the person already uses is planned `unchanged` and left as it is (`BundleExtras.skip_named_collections`, set only by the catalogue, so a bundle file import keeps making what it holds). The first such entry is **Loans** (`entries/loans.json`): a _Lent to_ connection from any item to a Person, with _Lent on_, _Due back_, _Returned on_ and _Note_, and the collections _Out on loan_ (returned on is empty) and _Overdue loans_ (also due back before today).

**Why:** the README has long said a loan is just a relationship; what was missing was a ready-made one and the views over it. Rules on a connection's own fields and dates relative to today already existed, so a loan needs no code of its own, only data. Letting entries carry collections makes any such starter set (purchases, memberships) shippable the same way.

**Tradeoffs:** a name match is by slug, so a person's own "Out on loan" is kept rather than replaced, even if its rule differs. A rule that says "before today" reads "before today" in its summary now, where a zero offset used to read "before 0 days from now".

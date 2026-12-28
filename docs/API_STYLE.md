# API style guide

How the HTTP API under `/api/v1` is shaped. The committed [`openapi.json`](../openapi.json) is the contract; this guide says what that contract should look like and which parts of it a tool enforces.

The conventions follow the [IBM API Handbook](https://cloud.ibm.com/docs/api-handbook), checked by IBM's [openapi-validator](https://github.com/IBM/openapi-validator), and borrow selectively from [Google's API design guide](https://cloud.google.com/apis/design) (AIPs). Where Menagerist differs, the reason is below. Route naming, request bodies and error wiring are documented with the code in [backend/README.md](../backend/README.md); this guide links to them rather than repeating them.

## How it is enforced

| Check                       | Task                            | What it catches                                                                  |
| --------------------------- | ------------------------------- | -------------------------------------------------------------------------------- |
| Path style tests            | `poe test-backend`              | Plural nouns, one word per segment, the hyphen allowlist, link and example shape |
| Valid OpenAPI 3.1           | `poe validate-schema`           | A malformed document                                                             |
| Schema is current           | `poe check-schema`              | `openapi.json` out of step with the API                                          |
| Breaking changes            | `api-breaking-changes` workflow | A removed or narrowed operation, field or status                                 |
| **Style lint (this guide)** | `poe lint-schema`               | The IBM rules, with the divergences below                                        |
| Every route has a caller    | `poe test-frontend`             | A route the app does not call and that is not pinned with who does               |

`poe lint-schema` runs in CI as "API schema style". Errors always fail, and every rule is now an error. Warnings are a ratchet for any rule added later at `warn`: [`scripts/api-lint/baseline.json`](../scripts/api-lint/baseline.json) records the count per rule, and a rule may not gain findings. After fixing some, run `poe lint-schema-baseline` and commit the lower counts. The ruleset is [`scripts/api-lint/.spectral.yaml`](../scripts/api-lint/.spectral.yaml); switching a rule off needs a reason in that file and, if it is a convention, a line here. An exception for a single schema or path goes under `overrides` in the same file, so the rule still guards everything else.

**Callers.** Every route is called by the app through the generated client, or is pinned in `frontend/tests/api-callers.test.ts` with who does call it: an address the API returns (pictures, downloads), an outside caller (probes, Prometheus, the browser) or API clients (plain reads). The test fails on a route with neither, and on a pin whose route is gone or that the app now calls. A route whose caller is still being built waits in `PENDING`, with where it is built.

**Before adding a route.** Look for an existing route that covers the case once it takes another parameter, and widen it rather than adding a narrow one: `item_id` on `lookup` and on the source search, `providers` on `comparison`, `from_item` on promote. A one-item form of a bulk route is the bulk route with one id (removing an item from a collection is `items/remove`). A new route is right when no route does what it does, or when folding it in would make an existing route mean two things: clearing out backups checks its preview with `If-Match`, not with a list of ids in its body, so `prune` still only applies the retention rule. Say in the pull request which routes you checked.

When a rule goes over its baseline the failure also lists the new findings by rule and schema path. The baseline holds only counts, so "new" means a finding that is not in the committed `openapi.json` on `origin/main` (or `main`); if neither ref exists, as in a shallow clone, it lists every warning of the rules that went over instead, up to 40 lines. To see every finding, run the validator directly:

```sh
cd scripts/api-lint && npx ibm-openapi-validator -r .spectral.yaml ../../openapi.json
```

The linter is its own small package, kept apart from the frontend because its dependency tree is large (about 1,200 packages) and would otherwise land in the frontend lockfile and its `npm audit` output.

## Resources and paths

- Plural nouns under `/api/v1`, `{thing_id}` path parameters, singletons for one-per-instance resources, and the signed-in account under `/me`: see [Route naming](../backend/README.md#route-naming).
- **Ids are `uuid7`, so a verb segment can never be mistaken for an id.** `/nodes/search`, `/nodes/random` and `/backups/prune` sit beside `/nodes/{node_id}` without ambiguity, and actions are `POST` sub-resources (`/restore`, `/purge`, `/duplicate`). Google's `:verb` custom-method syntax exists to avoid that clash for slug-keyed resources; we do not need it. **A resource addressed by a slug would break this rule**, so give it an id route and look it up with a filter instead of adding a slug path.
- JSON property names, enum values and query parameters are `snake_case`. (Google uses camelCase; IBM and this API use snake_case.)
- A sub-resource of a soft-deletable resource follows the trash pattern: `GET /x/deleted`, `POST /x/{id}/restore`, `DELETE /x/{id}/purge`.

## Methods and status codes

- `GET` reads and never changes state, and **never asks an outside service** (TMDB, Open Library): a `GET` carries no protection against another site asking it, and browsers and link previews may fetch one ahead, so either could spend a source's rate or key on the person's behalf. Such a read is a `POST` action instead (`POST /enrichment/lookup`, `POST /enrichment/sources/{provider}/kinds/{kind}/search`). `POST` creates (201 with the new resource, linked to its `GET` through OpenAPI `links`) or runs an action. `PATCH` changes some fields of a resource and is declared as `application/merge-patch+json` (RFC 7396): an omitted field is unchanged and `null` clears an optional one. The server parses it as ordinary JSON, so `application/json` still works for existing scripts, but the contract lists only the merge-patch type. `PUT` replaces, and is used for idempotent sets such as `PUT /collections/{id}/items` and `PUT /examples/{pack_id}/installation`. `DELETE` removes (204).
- Domain validation is **400**, a missing or hidden resource **404**, a clash **409**, a failed `If-Match` **412**, an unchanged `If-None-Match` **304**, throttling **429** with `Retry-After`. A request FastAPI cannot parse is **422**; see [Collection errors](DECISIONS.md#collection-errors-400-for-domain-validation-422-for-malformed-requests). IBM prefers 400 for both; we keep 422 because the generated client and tests rely on it.
- 403 is for an authenticated user lacking a permission, documented with `x-required-permission`.

## Errors

Every 4xx and 5xx body is RFC 9457 `application/problem+json` with `type`, `title`, `status`, `detail` and `instance`, and every operation documents its errors with an example. See [Error handling wiring](../backend/README.md#error-handling-wiring) and the "Every new route response needs an accurate example" paragraph in the backend README. Do not return `application/json` errors (the IBM rule that asks for it is off).

## Lists and pagination

A list returns a **bare JSON array**, and paging lives in headers, in the style of GitHub's API:

- Keyset pagination: `?after=<cursor>&limit=<n>`, never an offset. The cursor is opaque to clients: pass back the one the `Link` header carries and read nothing into it.
- `Link` (RFC 8288) carries `rel="next"` while there is another page, and `rel="first"` on every page after the first, joined by a comma with `next` first; a one-page list has no `Link`. There is no `prev` or `last`: a cursor holds a position in the order and only goes forward, so a previous page is one a client already holds the address of (it keeps the URLs it has been given), and a last page would need the whole list counted and ordered backwards. The `first` URL is the request without `after`, and the next URL repeats the request's other parameters, so `sort`, `order` and `q` carry on to every page. Read the cursor from the `next` link only.
- `Total-Count` is the number of items matching the filters, with `Total-Count-Capped: true` when a search stopped counting at its cap and the number is a lower bound. It is the same on every page, so a client shows "11–20 of 23" from any of them. Every list sends it except where counting is not cheap or not defined: a search of items counts to a cap, a list of collections filtered by `item_id` is filtered after the rows are read, and the contents of an item are walked, not counted. The SQL lists count with one extra query, `with_total` on `keyset_page`, over the same rows without the cursor condition.

### Sort, order and search

A list route that pages declares all four of `after`, `limit`, `sort` and `order`, and adds `q` where it has text to search. `PageParams`, `SearchPageParams` and, for lists that default to newest first, `NewestFirstPageParams` and `NewestFirstSearchPageParams` in `entrypoints/api/shared/http/parameters.py` declare `after`, `limit` (`ge=1, le=100`, default 50), `sort` and `order`, and `q` for the searchable form. They are generic over the route's sort enum, so a route takes `page: Annotated[SearchPageParams[CollectionSort], Query()]` and writes only that enum. FastAPI flattens the fields into ordinary query parameters, so the schema and generated client are the same as if each were declared on the route, and `page.sort` is typed as the enum. A route with a different cap subclasses the model and overrides `limit`.

| Parameter | Meaning                                                                                                  |
| --------- | -------------------------------------------------------------------------------------------------------- |
| `sort`    | One key from the route's own allow-list, declared as an enum so the generated client types it. Repeat it for up to three keys (`sort=name&sort=updated_at`), each breaking the ties of the one before. Leaving it out sorts by `id`. |
| `order`   | `asc` (the default) or `desc`. It applies to `sort`, or to `id` when `sort` is left out, so `order=desc` alone lists the newest first. Repeat it to give each `sort` its own direction, in the same order: `sort=name&sort=updated_at&order=asc&order=desc`. A key with no direction takes the list's default, and more directions than keys is a 422. |
| `q`       | Keep the rows whose searchable text contains this, ignoring case and accents, the same matching as the main search. At most 200 characters. |

- **Keys:** the name of the response field the list is ordered by, so a client sorts by what it sees. A route offers only the keys that carry meaning for it (typically `name`, `created_at`, `updated_at`, and the route's own, such as `slug` or `kind`), and documents them in the enum. Sorting by a custom field is only for item search, which has its own query-body `sort`.
- **Ids:** `GET /nodes` takes a repeated `id` (up to 100) to read particular items in one request, such as the other ends of an item's connections. An id you cannot see is left out, so the `Total-Count` is of what was found; a smart collection cannot be listed by id.
- **Search:** every list with text a person would look for takes `q`; the others (personal exports, a job's runs, the registries) do not. It reads the fields a person sees and names the row by: a type's label, slug and description (and a connection type's reverse label); a saved field's label and description; a scheduled task's title and description; a connection's type, its own details and the names of the items at its two ends; an item's name and type, and a collection's name, in the recently deleted lists; a token's name; a device's name and platform and a session's platform; an account's username, display name and role; a backup's label and app version; an uploaded file's name. An administrator's list of sessions also reads the browser and the IP address, which the lists of a person's own devices and sessions leave out, because they would only show a person their own. A blank `q` is no filter, `%` and `_` match themselves, and the in-memory lists use the same folding as the database ones (`shared_kernel/text.py`, `platform/text_search.py`).
- **Page size:** `limit` is 1 to 100 on every list. The paging helpers also never return more than 1,000 rows in a page, so a caller that builds a request itself cannot ask for everything. A client that needs every row follows `Link` to the end.
- **Default order:** `id` ascending, which is creation order because ids are uuid7. A route that lists something other than live rows in creation order says so on its own description: the recently deleted lists run newest deletion first.
- **Recently deleted** lists offer `deleted_at` and `name`, and default to `deleted_at` with `order=desc`: the most recently deleted first. A cursor holds a position, not a row, so restoring or purging the row it points at does not end the list.
- **The contents of an item** (`/nodes/{id}/contents`) comes in (depth, id) order from walking its connections, so it takes no `sort` or `order`, and its `after` is the id of the last item of the previous page. The lint rule exempts it.
- **Several keys:** `sort` and `order` pair by position, so `order=desc` alone reverses only the first key. A key named twice, more than three keys, or more directions than keys is a 422. Both are typed arrays in the schema, so the generated client still checks each key against the route's enum. Write the repeated parameters in the address (`?sort=name&sort=created_at&order=asc&order=desc`: name, then newest created first), because the interactive docs at `/api/docs` draw each array as a list picker, which cannot keep the order its values were chosen in: it sends them in the enum's own order, so "name then created" and "created then name" are the same request there, and the pairing of directions with keys can be lost. Real clients are unaffected: the generated TypeScript client and curl send the parameters in the order given. The schema keeps the enum, because the frontend's sortable tables rely on the typed keys; the descriptions of `sort` and `order` say so, and a test checks that their example parses to the order it claims. A single `?sort=name&order=desc` is the same request as before. A smart collection's list orders through the search engine, which takes one key, so a second key there is a 400.
- **Ties and gaps:** every sort adds `id` as the final key, in the direction of the last key (or of `order` when there is no key), so rows with equal values keep a fixed order and a page never repeats or skips one. A row with no value for the key (an empty optional field) sorts after the rest in both directions.
- **Text keys** compare ignoring case, using the database's collation.
- **The cursor** is base64url JSON holding a version, the sort keys and their directions, the last row's value for each key, and its id, so the next page resumes from that row. It is not signed, because it grants no access: the actor's scope applies to every page, and a forged cursor can only land on another page of rows the actor may already see. It is only valid with the `sort` and `order` that produced it. A bare id is still accepted as a cursor for the default order, so links and clients from before sorting keep working.
- **When values change between pages** the cursor stays valid, and a row that was edited may be seen twice or missed. That is the usual keyset trade-off, and the price of never counting rows from the start.
- **Errors:** an unknown `sort` or `order` is an unparseable request, so a 422 problem listing the accepted values, like any other enum parameter. A cursor that cannot be read, or that came from a different `sort` or `order`, is a 400 problem.
- **No offsets, even for tables:** a table pages with "next" and shows `Total-Count`; it does not jump to page 3 of 12. Counting from the start is slow on a large list and wrong once rows change, and the sort and search controls find a row faster than the page number would.

IBM's handbook prefers an envelope (`{"nodes": [...], "limit": ..., "next": ...}`). We keep arrays because the headers carry everything the envelope would and the generated client stays simple. `ibm-no-array-responses` and `ibm-collection-array-property` follow from this and are off. Changing it later would be a breaking change to every list endpoint.

## Aggregates

`POST /edges/search` searches connections with the same `{v, where, sort}` query as `POST /nodes/search`, narrowed to what a connection has: a field of a connection type (it names the type; a place operator on a location field included), its `text` (the type, the details or an end item's name, as `q` on the list) and its `type` (a connection type and its subtypes). The sort is `created`, `updated`, `field` or `distance`. A condition about anything else is a 400 naming its path. It pages by cursor and caps its total like the item search; `GET /edges` stays the plain list.

`POST /collections` takes `kind: "connections"` with a `definition` to make a collection of connections: the definition is a search as for `POST /edges/search`, the collection's `item_count` counts the connections it finds, and its items are read by running that search. Items cannot be added to it (409), and it is left out of the collections an item is in.

`POST /nodes/aggregate` totals, averages, counts or compares fields over the items a condition tree matches. It is a `POST` because the tree is a body, as for `POST /nodes/search`, and it changes nothing. The `query` is parsed and resolved by the search's own code, so the items aggregated are exactly the ones a search for it lists, and a smart collection or a collection's items are just a query. Each of 1 to 10 `measures` is a function (`count`, `sum`, `avg`, `min`, `max`, `distinct`) over one item type's field (`type` and `key`) or every type field copied from a saved field (`origin`); `count` with no field counts the items.

- **Kinds:** `sum` and `avg` read numbers, durations, ratings and money; `min` and `max` also dates; `distinct` also text, choice and yes/no values; `count` counts the items that have a value. A function the field's kind cannot answer is a 400 at the measure's path, as is a saved field whose copies are of different kinds.
- **Money is never converted.** A money measure has no `value`: `currencies` has one entry for each currency found, sorted by code. A count of items with an amount is one number.
- **Missing values are left out**, so an average is over the items that have one. A field of the wrong shape (text where a number goes) counts as missing. With nothing to read the answer is `null`, and a count is 0.
- **A field that no longer exists** gives no value and a warning at the measure's path, as a stale condition does in a search.
- **Exact and rounded.** Sums and averages are taken as exact decimals in the database and given to six places, so adding 0.1 and 0.2 gives 0.3. The totals are not capped; the route shares the search's rate limit and condition limits.
- **Only your items, and only your item types.** The scope is its own `WHERE` term, as in a search.

### Groups

`group_by` splits the items before measuring, so the same measures are answered within each group: `by` is `field` (a text, choice, multiple-choice or yes/no field, named as a measure's is), `related` (the item at the other end of a connection), `type` (the item type) or `tag`. The response then has `groups`, one `{key, label, count, measures}` for each, and `other` when the limit cut some off; without `group_by` both are `null`.

- **Order and limit.** Groups sort by `order`: `key` (the default, ascending), `count` or one `measure` by its index (high to low unless `descending` says otherwise). Ordering by a money measure is a 400, as money is never converted into one number. `limit` is 1 to 100, and 100 when left out. Groups with nothing to sort by, and the unset group when sorting by key, come last.
- **`other` is the groups left out**, with how many there were (`groups`), the items in any of them (`count`, each counted once) and the measures taken over those items. A response that shows every group has no `other`.
- **Items with no value are in an unset group:** `key` is `null` and `label` says what is missing: `No tag`, `No item type`, `Not connected` for a relationship, or `Unset` for a field. So are items of a type that does not have the field, and a value of the wrong shape.
- **Related items.** `by: related` takes the `relationship` slug and a `direction` (`out`: the items this one points to, `in`: the items pointing to it, `any`, the default, either), read as a `connection` condition reads them: live connections to live items in your scope, and a relationship with no direction is read from either end. A group's `key` is the related item's id and its `label` its name, sorted by name when ordering by key. An item with no such connection is in the unset group (`Not connected`), and a relationship that no longer exists gives no groups and a warning at `group_by`.
- **An item can be in several groups.** A multiple-choice field, the tags and an item's connections put an item in every group it belongs to, so group counts and totals can add up to more than `items`, and a measure over `groups` is not a measure over the whole. `other` is the one place an item is counted once.
- **Money stays per currency** inside each group, and a group where no item has an amount has no currencies.
- **A grouping field that no longer exists** gives no groups and a warning at `group_by`; a field of any other kind (number, money, date), or a saved field of mixed kinds, is a 400 there.

## Request headers

### `Time-Zone`

Decides what "today" means. The value is an IANA zone name such as `Europe/London`. A missing, malformed or unknown name is not an error: the request falls back to the server's zone (`MENAGERIST_TIME_ZONE`, see [settings](settings.md)). A script with an API token that sends no header therefore gets the server's today.

It changes two kinds of answer:

- **Relative dates** in a condition ("in the last 30 days", "this year") in item search, counts, aggregates, the map, random item, connection search, everything search, and in a smart collection's items, counts and totals.
- **Computed fields** (`computed`) on `GET /nodes/{id}` and its update. An age or a countdown changes with the date, not with an edit, so these values are part of that response's weak `ETag`: the same item read on two dates has two ETags, and `If-Match` from a read still works on the update because it is built the same way. Lists leave `computed` null.

Only the operations that depend on it declare it, so `openapi.json` and the generated client show it exactly there (for example `list_nodes`, `search_nodes`, `get_node`, `update_node`, `get_collection`). Only requests that read today use it; it does not move the scheduled tasks, which run in the server's zone.

The web app sends it on every request, from the person's chosen zone or else the browser's. Browsers from another origin may send it (it is in the CORS allow list). Anyone writing an integration that acts for a person should pass that person's zone.

## Conditional requests

`GET` responses carry a weak `ETag` (see [Weak ETags](DECISIONS.md#weak-etags-to-survive-a-compressing-proxy-open-question-76)), `If-None-Match` returns 304, and `PATCH` honours `If-Match` and answers 412 with a problem body and the current `ETag`. A route takes `ConditionalGetDep` or `ConditionalPatchDep`, which declare `If-None-Match` or `If-Match` as parameters so they appear in `openapi.json` and the generated client. The date forms, `If-Modified-Since` and `If-Unmodified-Since`, are honoured but not declared, so the contract steers clients to ETags as IBM recommends. One action uses the same pair without a `GET`: `POST /backups/prune` answers with an `ETag` naming the backups it deleted or, as a dry run, would delete, and a delete sent with that `If-Match` goes ahead only while the same backups would go (412 otherwise), so a person deletes only what they were shown. `ibm-etag-header`, which expects a `GET` beside an `If-Match`, is off for that path.

## Request bodies, names and models

Request bodies are named Pydantic models, with multipart uploads as the one exception: see [Request bodies](../backend/README.md#request-bodies-named-pydantic-models-not-form-fields). Operation ids are `verb_noun` (`list_nodes`, `get_node`, `count_nodes`, `restore_node`). A name that reads as a number (`count_*`) returns a number.

A list route returns a bare array (`response_model=list[PresetResponse]`), never an object wrapping one, and its operation id is `list_<plural>` (`list_presets`, `list_example_packs`). An install route is `install_<noun>` (`install_example_pack`). IBM's rules for list envelopes and path-derived operation ids are off, so match the existing routes rather than IBM's suggestions.

## Where we differ from the sources

| Source         | Their convention                   | Ours                                               | Why                                                         |
| -------------- | ---------------------------------- | -------------------------------------------------- | ----------------------------------------------------------- |
| IBM            | List envelope                      | Bare array, paging headers                         | Headers carry the same data; see above                      |
| IBM            | Errors as `application/json`       | RFC 9457 `application/problem+json`                | A standard media type for errors                            |
| IBM            | 400 for every invalid payload      | 400 for domain rules, 422 for unparseable requests | FastAPI behaviour; the client depends on it                 |
| IBM            | No hyphen in path segments         | `node-types`, `edge-types` only                    | Pinned by `HYPHENATED_SEGMENTS`                             |
| IBM            | Bounds and formats on every scalar | Only where they carry meaning                      | Generated noise; add `ge`/`le`/`max_length` for real limits |
| IBM            | `...Prototype` / `...Patch` request schema names | `XxxRequest`                  | Names the generated client's types; see the backend README  |
| IBM            | Shared path parameters on the path item | Declared on each operation                    | How FastAPI emits them                                      |
| IBM            | Dictionaries with one value type   | Free-form JSON for field values, preset definitions and search queries | Field types validate them, not the schema |
| IBM            | Operation ids derived from the path | `verb_noun` with the domain's verbs (`revoke_session`) | Names the generated client's functions               |
| IBM            | `errors` and `trace` on every error | RFC 9457; `errors` only on validation              | The standard's shape; a trace would leak internals          |
| IBM            | snake_case enum values             | Permissions are `module:resource:action`           | Scope-style, like OAuth scopes; each part is snake_case     |
| IBM            | No `const`, no `$ref` siblings     | Both allowed                                       | Valid OpenAPI 3.1 (JSON Schema 2020-12)                     |
| IBM            | A `servers` entry                  | None                                               | Self-hosted: each instance has its own origin               |
| IETF health draft | camelCase health properties     | Kept on the probes (`componentType`)               | Follows draft-inadarei-api-health-check                     |
| Google AIP-136 | `:verb` custom methods             | `/verb` sub-resources                              | Ids are uuid7; no slug paths to clash with                  |
| Google AIP-193 | `google.rpc.Status` errors         | RFC 9457                                           | HTTP-native                                                 |
| Google AIP-158 | `page_token` / `page_size`         | `after` / `limit` + `Link` header                  | Keyset on a time-ordered id                                 |
| Google (JSON)  | lowerCamelCase                     | snake_case                                         | Matches the Python models and IBM                           |

## Adding or changing an endpoint

1. Follow the naming and status rules above and the [route checklist](../backend/README.md#route-naming).
2. Run `poe dump-schema`, then `poe lint-schema`. A new route must not add findings: describe its parameters, properties and schemas with `description=`, and give each response model an example in `json_schema_extra`, which `openapi_examples.py` copies onto every success response that returns it. A parameter without a description is an error, and so is a DELETE with a body (use query parameters). For the ones that recur (`after`, `limit`, `node_id` and the other ids, a field's `key`) use the aliases in `entrypoints/api/shared/http/parameters.py`.
3. If the lint rejects something that is right for this API, change `.spectral.yaml` with a comment saying why, and add a row to the table above.

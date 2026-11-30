# Open Library Enrichment Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Open Library as the first real enrichment provider: search for a book by ISBN, title or author, and fetch one edition's details, off by default and needing no key.

**Architecture:** One `OpenLibraryProvider` in the `enrichment` module's `adapters/providers/`, implementing the `EnrichmentProvider` port from #357 over the shared `OutboundHttp`. It lives behind its own settings group `enrichment_open_library` (the `enabled` switch from `EnrichmentProviderSettings`) and is added to the real `ProviderRegistry`. It returns Open Library's own field names; mapping them onto an item type's fields is #358's job.

**Tech Stack:** Python 3.14, the shared `OutboundHttp` (`shared_kernel/outbound_http.py`), pydantic-settings, pytest with `InMemoryOutboundHttp`, mypy strict.

**Spec:** GitHub issue #365 ("Enrichment provider: Open Library"), part of #356; the foundation and its decisions are in #928 / `docs/DECISIONS.md` ("Enrichment providers sit behind a port, each off until its own switch is on"). Open Library's own documentation is its OpenAPI spec (`https://openlibrary.org/openapi.json`, 3.1.0) and its developer page (`https://openlibrary.org/developers/api`); the response shapes below were checked live against them on 2026-11-30.

## Global Constraints

- Branch from `main` after #928 (#357) has merged. The user has asked for commits and PRs in this session: no Claude markers in commits or the PR, no milestone on the PR.
- British English in copy, comments and docs. Python 3.14 typing: no quoted annotations, no `from __future__ import annotations`, strict mypy.
- Dependency direction `entrypoints -> adapters -> application -> domain`; the provider is an adapter and may import the domain and ports only. Any HTTP goes through `OutboundHttp`; `tests/architecture/test_outbound_http_client.py` fails any other client.
- Every setting is read through a settings class; the variable is `MENAGERIST_ENRICHMENT_OPEN_LIBRARY_ENABLED`, flat, no `env_nested_delimiter`. The provider is off by default.
- Domain and application stay at 100% coverage (`poe coverage`); adapters 80%.
- No API key, no cache, no throttle in this issue: the cache and throttle are #361, images are #364, the type-level "Enrich from" choice and button are #358.
- **Open Library's usage rules** (developer page): requests are for human-driven lookups, not bulk or backend use; responses should be cached; the application should identify itself with a User-Agent that has a contact address (3 requests a second when identified, 1 when not). The shared client already sends `Menagerist/<version> (+<repository>[; contact: ...])`, so the docs tell an admin to set `MENAGERIST_HTTP_CONTACT`. Bulk enrichment (#362) must not use this provider before the throttle and cache (#361) exist.
- **Documented, current endpoints only.** Open Library's developer page calls the Search API "preferred" and the Books API (`/api/books?bibkeys=`) "legacy... may be phased out"; this provider uses `/search.json` and `/books/{olid}.json`. Its search schema "is not guaranteed to be stable, but most common fields should be safe", so parsing tolerates missing fields and ignores unknown ones, and a key may come with or without its `/works/` or `/books/` prefix (the docs show both).
- **Covers and rights.** Cover images are addressed by cover id (`covers.openlibrary.org/b/id/{id}-L.jpg`), which is not rate limited; ISBN-addressed covers are limited to 100 requests per IP per five minutes and answer 403 beyond that. Open Library says not to crawl covers and asks for a courtesy link back to the book's page (the `url` field serves that). It asserts no new copyright over its database, but cover art may carry its publisher's rights: this issue only records a URL, and whether #364 stores a copy or hotlinks is decided there.

## Review Focus

Failure modes the issue implies but no task's tests would otherwise exercise, most likely first:

1. **An ISBN as people write it:** `978-0-14-032872-1`, `0 14 032872 6`, a trailing lower-case `x` (ISBN-10 check digit), and a number that is ISBN-shaped but has a bad check digit. The first three look up by ISBN; the last falls back to a title search, never a crash. (Task 1, Task 3)
2. **A sparse record:** an edition with no authors, no cover and no page count (Open Library has many; edition `OL43684247M`, ISBN `9780000000002`, has no authors and no cover). Fields are empty lists or `None`, never a `KeyError`. (Task 3)
3. **Open Library slow, down or rate limiting:** a timeout, a 429, a 5xx or a refused connection, on either of a fetch's two requests, gives one friendly error that says the source could not be reached, never a raw exception and never a half-filled record, and does not log the request query. (Task 3)
4. **Text that is awkward in a URL:** `Fahrenheit 451 & more #1`, accents, a 5,000-character paste, and blank text. Text goes as a query parameter (encoded by the client), is cut to 200 characters, and blank text makes no request. (Task 3)
5. **A reply that is not what it claims:** an HTML error page with a 200 status, a JSON list where an object is expected, a redirect to another host. Each is a friendly "unexpected reply" error, not a crash and not trusted. (Task 3)

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/src/app/modules/enrichment/domain/book_identifiers.py` (new) | Pure helpers: ISBN normalisation and check digits; a year out of free-text publish dates |
| `backend/src/app/modules/enrichment/domain/errors.py` (modify) | Adds `ProviderUnavailableError` |
| `backend/src/app/platform/config/enrichment_open_library.py` (new) | `OpenLibrarySettings`: the provider's settings group (no fields beyond `enabled`) |
| `backend/src/app/platform/config/__init__.py` (modify) | Lists the class in `ALL_SETTINGS` and its getter in `INSTANCE_SETTINGS` |
| `backend/src/app/modules/enrichment/adapters/providers/open_library_provider.py` (new) | `OpenLibraryProvider`: search and fetch over `OutboundHttp`, mapping to field names |
| `backend/src/app/modules/enrichment/adapters/api/dependencies.py` (modify) | `get_provider_registry()` returns the real provider |
| `docs/DEPLOYING.md`, `docs/DECISIONS.md` (modify) | How an admin turns a source on; the mapping and id decisions |
| `backend/tests/modules/enrichment/...` (new, mirrors the above) | Unit tests and recorded fixtures |

The provider is one file (~150 lines): search, fetch, one parse helper per response shape. If it grows past that, split the response parsing into `open_library_mapping.py`.

---

### Task 1: ISBN and publish-date helpers

**Files:**
- Create: `backend/src/app/modules/enrichment/domain/book_identifiers.py`
- Test: `backend/tests/modules/enrichment/domain/test_book_identifiers.py`

**Interfaces:**
- Produces: `normalise_isbn(text: str) -> str | None` (the ISBN as bare digits, ISBN-10 keeping a trailing `X` upper-cased, or `None` when `text` is not a valid ISBN-10 or ISBN-13); `publish_year(text: str | None) -> int | None`.

- [ ] **Step 1: Write the failing tests** in `test_book_identifiers.py`, parametrised:
  - `normalise_isbn`: `"978-0-14-032872-1" -> "9780140328721"`, `"0 14 032872 6" -> "0140328726"`, `"080442957x" -> "080442957X"`, `"9780140328722"` (bad check digit) `-> None`, `"12345"` `-> None`, `"Fantastic Mr Fox" -> None`, `""` `-> None`, `"978014032872"` (twelve digits) `-> None`.
  - `publish_year`: `"October 1, 1988" -> 1988`, `"1985" -> 1985`, `"c1999" -> 1999`, `"Spring 2004" -> 2004`, `"12345" -> None` (not a four-digit year on its own), `"" -> None`, `None -> None`, `"1066 BC" -> 1066`.
- [ ] **Step 2: Run** `poe test-backend --mode agent -w 0 tests/modules/enrichment/domain/test_book_identifiers.py`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement** both functions. ISBN-13 check: weights 1 and 3; ISBN-10 check: weights 10 down to 1 with `X` as 10. The year is the first run of exactly four digits (`\b\d{4}\b`) between 1000 and 2999.
- [ ] **Step 4: Run** the same command. Expected: PASS. Also `poe lint-backend --mode agent` and `poe typecheck-backend --mode agent`.
- [ ] **Step 5: Commit** `feat: read ISBNs and publish years for book sources (#365)`.

---

### Task 2: The provider's settings group

**Files:**
- Create: `backend/src/app/platform/config/enrichment_open_library.py`
- Modify: `backend/src/app/platform/config/__init__.py` (`ALL_SETTINGS`, `INSTANCE_SETTINGS`, `__all__`, imports)
- Test: `backend/tests/platform/test_enrichment_provider_settings.py` (add a case), existing `test_settings_registry.py` covers listing

**Interfaces:**
- Produces: `class OpenLibrarySettings(EnrichmentProviderSettings, group="enrichment_open_library", label="Open Library")` with no extra fields; `get_open_library_settings() -> OpenLibrarySettings` (cached, as the other getters).

- [ ] **Step 1: Write the failing test:** `OpenLibrarySettings().enabled is False`, and with `MENAGERIST_ENRICHMENT_OPEN_LIBRARY_ENABLED=true` it is `True`; the descriptor `enrichment_open_library.enabled` is instance-scoped.
- [ ] **Step 2: Run** `poe test-backend --mode agent -w 0 tests/platform/test_enrichment_provider_settings.py`. Expected: FAIL (import error).
- [ ] **Step 3: Implement** the class and getter; add it to both tuples and `__all__`, keeping each list alphabetical as the file does.
- [ ] **Step 4: Run** `poe generate-settings-docs`; `.env.example` and `docs/settings.md` gain `MENAGERIST_ENRICHMENT_OPEN_LIBRARY_ENABLED` ("Admin setting", default `false`). Run `poe test-backend --mode agent -w 0 tests/platform tests/architecture`. Expected: PASS. (`test_settings_registry` and `test_enrichment_provider_groups` now check the real class; the latter is no longer vacuous once Task 4 registers the provider.)
- [ ] **Step 5: Commit** `feat: add the Open Library settings group (#365)`.

---

### Task 3: The Open Library provider

**Files:**
- Create: `backend/src/app/modules/enrichment/adapters/providers/open_library_provider.py`
- Modify: `backend/src/app/modules/enrichment/domain/errors.py`
- Create fixtures: `backend/tests/modules/enrichment/adapters/fixtures/open_library/` (`isbn_search.json`, `search_fox.json`, `edition_full.json`, `work_full.json`, `edition_sparse.json`, `work_sparse.json`, `empty_search.json`, `edition_redirect.json`, `edition_deleted.json`)
- Test: `backend/tests/modules/enrichment/adapters/test_open_library_provider.py`

**Interfaces:**
- Consumes: `OutboundHttp.get(url, *, headers=None, params=None, max_bytes=None) -> OutboundResponse` and `OutboundHttpError` (with `.failure`); `normalise_isbn`, `publish_year` (Task 1); `ProviderInfo`, `RecordKind`, `Candidate`, `EnrichedRecord`; `UnknownRecordKindError`, `NotFoundError`.
- Produces: `class ProviderUnavailableError(UnavailableError)` in `enrichment/domain/errors.py`; `class OpenLibraryProvider` with `__init__(self, http: OutboundHttp)`, the property `info` returning `ProviderInfo(key="open_library", label="Open Library", kinds=(RecordKind(key="book", label="Books"),), needs_api_key=False)`, `async search(self, kind: str, text: str, *, limit: int = 10) -> list[Candidate]`, `async fetch(self, kind: str, external_id: str) -> EnrichedRecord`; module constants `BASE_URL = "https://openlibrary.org"`, `MAX_BODY_BYTES = 1_048_576`, `MAX_TEXT = 200`.

**Decisions this task pins:**
- **The id is an Open Library edition id** (`OL7353617M`). It is read out of any key with `OL\d+M` in it (`/books/OL7353617M`, bare `OL7353617M`) and must match `^OL\d+M$` when given to `fetch`; anything else is a `NotFoundError` with no request.
- **Search is one request for ISBN and text alike:** `GET /search.json` with `q` (`isbn:<isbn>` when `normalise_isbn` accepts the text, else the text cut to 200 characters), `limit` clamped to 1..20, and `fields=key,title,author_name,first_publish_year,editions,editions.key,editions.title,editions.publish_year,editions.cover_i`. Open Library returns works; with `editions` requested each work carries its **best matching edition** first (its own relevance: matches the query, then language, readable, has a cover), and for an ISBN query that is the edition with the ISBN. A candidate's id is `editions.docs[0].key`; a work with no edition is left out. The subtitle is up to two authors joined by `, ` then ` (<year>)`, the year being `editions.docs[0].publish_year[0]` else `first_publish_year`. Blank text returns `[]` with no request. (`lang` is not sent: the port carries no language yet.)
- **fetch is two sequential requests,** both documented:
  1. `GET /books/{id}.json` (the edition record): title, subtitle, publishers (a list of strings), publish_date, number_of_pages, isbn_10 and isbn_13 (lists), covers (a list of ids, `-1` meaning none). A 404, or a record whose `type.key` is `/type/delete`, is `NotFoundError`. A record whose `type.key` is `/type/redirect` (a merged edition) is followed **once** to its `location`, which must itself match `^/books/OL\d+M$`; a second redirect is `ProviderUnavailableError`.
  2. `GET /search.json` with `q=edition_key:{id}`, `fields=author_name,subject`, `limit=1`: the work's author names and subjects. No doc means no authors and no subjects, which is not an error. (The edition record names its authors only by key, and its search index carries no page count or subjects, so this is the cheapest complete route: two requests, not one per author.)
- **Fields returned** (Open Library's own names; missing data is an empty list or `None`): `title: str`, `subtitle: str | None`, `authors: list[str]`, `publishers: list[str]`, `publish_date: str | None`, `publish_year: int | None` (from `publish_year()`), `page_count: int | None`, `subjects: list[str]` (at most 20), `isbn_13: str | None` and `isbn_10: str | None` (first of each), `cover_url: str | None` (`https://covers.openlibrary.org/b/id/{id}-L.jpg` for the first cover id above zero), `url: str` (`https://openlibrary.org/books/{id}`). `cover_url` is recorded, never downloaded (#364).
- **Network discipline:** `max_bytes=MAX_BODY_BYTES`; never `admin_configured`; after each call, `urlsplit(response.url).hostname` must be `openlibrary.org`. `OutboundHttpError` (any failure), 429, any 5xx, any other non-200, a body that is not JSON or not the expected shape, and a redirect to another host are all `ProviderUnavailableError` with a short sentence naming the source ("Open Library could not be reached just now. Try again later." / "Open Library sent a reply Menagerist could not read."). If the second request of a fetch fails, the whole fetch fails; a record is never returned half filled. Failures are logged at warning level with the failure kind and no query text.

- [ ] **Step 1: Capture fixtures.** From the repository root, fetch with `curl -s -L -A "Menagerist-fixtures (contact via the repository)" '<url>'` and save trimmed JSON (keep only the keys named above): `isbn_search.json` from `https://openlibrary.org/search.json?q=isbn:9780140328721&limit=1&fields=key,title,author_name,first_publish_year,editions,editions.key,editions.title,editions.publish_year,editions.cover_i`; `search_fox.json` from the same URL with `q=fantastic+mr+fox&limit=2`; `edition_full.json` from `https://openlibrary.org/books/OL7353617M.json`; `work_full.json` from `https://openlibrary.org/search.json?q=edition_key:OL7353617M&fields=author_name,subject&limit=1`; `edition_sparse.json` from `https://openlibrary.org/books/OL43684247M.json` (no authors, no covers); `work_sparse.json` from the same search for `OL43684247M` (subjects but no `author_name`); `empty_search.json` is `{"numFound": 0, "start": 0, "docs": []}`; `edition_redirect.json` and `edition_deleted.json` are hand-written one-liners shaped `{"type": {"key": "/type/redirect"}, "location": "/books/OL7353617M"}` and `{"type": {"key": "/type/delete"}}` (state in the test file that they are hand-written from the documented record types, since no live example was found). Put each source URL in a comment in the test file, not in the JSON. Space the `curl` calls a second apart.
- [ ] **Step 2: Write the failing tests** (`InMemoryOutboundHttp`, `reply(url, OutboundResponse(...))`; registered URLs are the bare endpoints, and each test asserts `http.requests[n].params`):
  - `test_an_isbn_with_hyphens_searches_by_isbn_in_one_request`: `"978-0-14-032872-1"` makes one request to `/search.json` with `params["q"] == "isbn:9780140328721"` and `"editions" in params["fields"]`, and returns one candidate `external_id == "OL7353617M"`, `title == "Fantastic Mr. Fox"`, `subtitle == "Roald Dahl (1988)"`.
  - `test_a_lower_case_x_isbn_10_is_normalised`: `"080442957x"` sends `q == "isbn:080442957X"`.
  - `test_an_isbn_shaped_number_with_a_bad_check_digit_is_searched_as_text`: `"9780140328722"` sends `q == "9780140328722"`.
  - `test_a_title_search_lists_candidates_with_the_best_edition`: from `search_fox.json`, two candidates, the first with `subtitle == "Roald Dahl (2009)"` and its id taken from the first edition in `editions.docs`, not from `edition_key`.
  - `test_a_work_with_no_edition_is_left_out`, `test_a_key_with_or_without_its_prefix_gives_the_same_id` (`"/books/OL1M"` and `"OL1M"` both give `OL1M`).
  - `test_blank_text_makes_no_request`, `test_text_is_cut_to_200_characters`, `test_limit_is_clamped` (`limit=0` sends `1`, `limit=500` sends `20`), `test_awkward_text_is_a_parameter_not_part_of_the_url` (`"Fahrenheit 451 & more #1"` leaves the recorded URL equal to the bare search URL and `params["q"]` equal to the text).
  - `test_fetch_makes_two_requests_and_maps_the_full_record`: `http.requests` is the edition URL then the search URL (`params["q"] == "edition_key:OL7353617M"`), and the fields are `title == "Fantastic Mr. Fox"`, `authors == ["Roald Dahl"]`, `publishers == ["Puffin"]`, `publish_date == "October 1, 1988"`, `publish_year == 1988`, `page_count == 96`, `isbn_13 == "9780140328721"`, `isbn_10 == "0140328726"`, `subjects` starting `["Animals", "Hunger"]` and at most 20, `cover_url == "https://covers.openlibrary.org/b/id/15152634-L.jpg"`, `url == "https://openlibrary.org/books/OL7353617M"`.
  - `test_fetch_of_a_sparse_edition_has_empty_fields`: `edition_sparse.json` and `work_sparse.json` give `authors == []`, `cover_url is None`, `page_count == 108`, `publish_year == 1985`, and a non-empty `subjects`; `test_a_cover_id_of_minus_one_is_no_cover`.
  - `test_fetch_with_no_work_found_still_returns_the_edition`: `empty_search.json` for the second request gives `authors == []` and `subjects == []`.
  - `test_a_merged_edition_is_followed_once`: the first reply is `edition_redirect.json` and a second edition URL reply is `edition_full.json`; the result is the full record. `test_a_redirect_to_something_that_is_not_an_edition_is_refused` (`location` `"/authors/OL1A"` gives `ProviderUnavailableError`, no third request) and `test_a_redirect_loop_is_cut_after_one_hop`.
  - `test_a_deleted_edition_is_not_found`, `test_fetch_of_an_unknown_edition_is_not_found` (404 on the edition URL; the second request is never made).
  - `test_fetch_rejects_an_id_that_is_not_an_edition_id_without_a_request`: `"../etc/passwd"`, `"OL1W"`, `""` raise `NotFoundError` and `http.requests == []`.
  - `test_a_kind_it_does_not_search_is_refused`: `kind="movie"` raises `UnknownRecordKindError`.
  - Failure table, parametrised over `search` and over each of a `fetch`'s two requests: `OutboundHttpError(OutboundFailure.TIMEOUT)`, `.NETWORK`, `.TOO_LARGE`; status 429; status 503; status 200 with body `b"<html>oops</html>"`; status 200 with body `b"[]"`; a response whose `url` is on another host: each raises `ProviderUnavailableError`, the message does not contain the query text, and a failure on the second request returns no record.
- [ ] **Step 3: Run** `poe test-backend --mode agent -w 0 tests/modules/enrichment/adapters/test_open_library_provider.py`. Expected: FAIL (module not found).
- [ ] **Step 4: Implement** `ProviderUnavailableError` and `OpenLibraryProvider` as specified above. One private `_get_json(path, params) -> object` does the request, status and host checks, and JSON parse, and is the only place that catches `OutboundHttpError`.
- [ ] **Step 5: Run** the same command, then `poe lint-backend --mode agent` and `poe typecheck-backend --mode agent`. Expected: PASS. Add the `ProviderUnavailableError` mapping to a router-level check in Task 4.
- [ ] **Step 6: Commit** `feat: add the Open Library provider (#365)`.

---

### Task 4: Register the provider and prove it end to end

**Files:**
- Modify: `backend/src/app/modules/enrichment/adapters/api/dependencies.py` (`get_provider_registry`)
- Modify: `backend/tests/modules/enrichment/adapters/test_enrichment_router.py` (`test_the_real_registry_has_no_sources_yet` becomes a new test)
- Test: `backend/tests/architecture/test_enrichment_provider_groups.py` (already checks every registered provider; now non-vacuous)

**Interfaces:**
- Consumes: `OpenLibraryProvider` (Task 3); `outbound_http()` from `app.platform.outbound_http` (the cached real client, as `modules/system/adapters/scheduling/jobs.py` uses it).
- Produces: `get_provider_registry()` returns `ProviderRegistry([OpenLibraryProvider(outbound_http())])`.

- [ ] **Step 1: Write the failing tests:**
  - `test_open_library_is_listed_only_when_turned_on` (router test with the real registry, `InMemoryProviderSettings` toggled): off gives `[]`; on gives `[{"key": "open_library", "label": "Open Library", "needs_api_key": False, "kinds": [{"key": "book", "label": "Books"}]}]`.
  - Replace `test_the_real_registry_has_no_sources_yet` (now false).
  - The existing architecture test must pass, and `test_the_check_finds_a_provider_with_no_settings_group` still finds a ghost.
- [ ] **Step 2: Run** `poe test-backend --mode agent -w 0 tests/modules/enrichment tests/architecture`. Expected: FAIL on the new listing test.
- [ ] **Step 3: Implement** the registry wiring.
- [ ] **Step 4: Run** the same command plus `poe dump-schema` and confirm `openapi.json` is unchanged (this adds no route). Expected: PASS, no schema diff.
- [ ] **Step 5: Commit** `feat: register Open Library as an enrichment source (#365)`.

---

### Task 5: Documentation, issue housekeeping and the gate

**Files:**
- Modify: `docs/DEPLOYING.md` (a short "Enrichment sources" section), `docs/DECISIONS.md` (one entry)

- [ ] **Step 1: Write `docs/DEPLOYING.md` section** "Enrichment sources": every source is off; an administrator turns Open Library on under Admin settings, Open Library, or with `MENAGERIST_ENRICHMENT_OPEN_LIBRARY_ENABLED=true` (which locks it in the app); it needs no key; what is sent (the ISBN or the typed title, with the shared User-Agent); that Open Library asks applications to identify themselves with a contact address, so set `MENAGERIST_HTTP_CONTACT` (identified requests get three a second instead of one), and asks that its API is used for people looking things up, not in bulk, with responses cached where possible; where to register an application (`https://openlibrary.org/developers/api`). Link `settings.md`.
- [ ] **Step 2: Write the `DECISIONS.md` entry** "Open Library is the first enrichment source", covering: the external id is an edition id, since an edition carries the publisher, page count and ISBNs that a work does not; the endpoints are the documented, current ones, because Open Library calls its Search API "preferred" and its Books API (`/api/books?bibkeys=`) "legacy... may be phased out"; one works search with the nested `editions` field serves both an ISBN and a text query and returns Open Library's own best-matching edition per work (language, readable, has a cover); a fetch is two requests (the edition record for page count, publishers, ISBNs and covers; a work search keyed on the edition for author names and subjects) because the edition names authors only by key and its search index has no page count or subjects, and it fails whole if either fails; merged and deleted editions are followed once or reported as not found; keys are read with or without their prefix since the schema is not guaranteed stable; free text goes to `q` so title and author both work; the field names are Open Library's own; the cover URL uses the cover id (not rate limited) and is recorded, not fetched, with the rights question left to #364; the shared client identifies the app and `MENAGERIST_HTTP_CONTACT` earns the higher rate limit (3 a second, from 1); lookups are for people, so bulk enrichment waits for the throttle and cache (#361); no `lang` is sent until the port carries a language; a second book source (UPC, regional coverage) is not part of this and is tracked on #896.
- [ ] **Step 3: Run the full gate:** `poe lint-backend --mode agent`, `poe typecheck-backend --mode agent`, `poe coverage --mode agent`. Expected: all pass, domain, application and shared kernel at 100%.
- [ ] **Step 4: Check the frontend is unaffected:** `poe generate-frontend-client` then `poe typecheck-frontend --mode agent`. Expected: PASS, no change (no route or schema changed).
- [ ] **Step 5: Commit** `docs: explain turning on Open Library and why it is built this way (#365)`.
- [ ] **Step 6: Open the PR** (plain body, no markers, no milestone, "Closes #365"; mention that it replaces #244 and what is left for #358 and #364). Then: comment on #896 that the "second book source" question from #365 is tracked there, and on #358 that the book example pack's "Enrich from" link to Open Library belongs with its type-level setting.

---

## Self-Review

- **Spec coverage:** search by ISBN, title and author (Task 3: ISBN path via the edition search, free text to `q`, author via free text); off by default, no key (Task 2); the usual fields and cover (Task 3 fields, `cover_url` recorded, download deferred to #364); the book pack's "Enrich from" (deferred to #358, recorded in Task 5); the second source decision (deferred and tracked, Task 5). Nothing in the issue is without a task or a stated deferral.
- **Types:** `normalise_isbn`/`publish_year` (Task 1) are consumed unchanged in Task 3; `OpenLibrarySettings` group `enrichment_open_library` matches the provider key `open_library` the architecture test derives; `ProviderUnavailableError` is defined in Task 3 and only raised there.
- **Proportion:** this plan is longer than the issue because the issue says what, and the plan pins ids, endpoints, fields, limits and failure mapping that two implementers would otherwise choose differently.

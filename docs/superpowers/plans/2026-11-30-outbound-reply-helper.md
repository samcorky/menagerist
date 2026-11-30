# One Checked Reply for Outbound Callers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the same four hand-rolled steps in every `OutboundHttp` caller (get, map transport failure, check the host, classify the status, parse JSON) with one small helper, without changing any caller's behaviour.

**Architecture:** A neutral helper in `shared_kernel/outbound_reply.py` raises one `OutboundReplyError` carrying a `ReplyProblem`; each caller keeps its own mapping from that to its own domain error, as `backend/README.md` already requires ("a caller maps `OutboundHttpError` onto its own errors"). The four callers are `GitHubReleaseProvider`, `GhcrPublishedImageProvider`, `CataasPictureSource` and `OpenLibraryProvider`.

**Tech Stack:** Python 3.14, `OutboundHttp` / `InMemoryOutboundHttp` (`shared_kernel/outbound_http.py`), pytest, mypy strict.

**Spec:** The user's request in session ("is there any duplicated code now we have a couple uses of the outbound http provider that could be dried out"), and #665 (the DRY pass). The behaviour to preserve is whatever the existing tests for the four callers assert.

## Global Constraints

- **Behaviour must not change.** The existing tests of the four callers are the proof and must pass unedited (`tests/modules/system/adapters/platform/test_github_release_provider.py`, `test_ghcr_published_image_provider.py`, `tests/modules/identity/adapters/cats/test_cataas_picture_source.py`, `tests/modules/enrichment/adapters/test_open_library_provider.py`). If one needs editing, stop and write a ledger ruling saying why the behaviour change is intended.
- Shared kernel stays at 100% coverage (`poe coverage`); no module imports another module's code; the helper takes an `OutboundHttp` and never builds a client; `tests/architecture/test_outbound_http_client.py` still passes.
- British English, Python 3.14 typing, no `from __future__ import annotations`, strict mypy. Commits are made by the user's request in this session, with no Claude markers.
- Stacked on `feat/open-library-365`: start only after that branch's final review is clean, since the Open Library provider is one of the four callers.

## Review Focus

1. **GHCR blob redirects.** GHCR serves blobs by redirecting to another host, so its calls must not check the host. The helper's `host` is optional and GHCR passes none; a test pins that a reply from another host is accepted when no host is given. (Task 1, Task 4)
2. **The statuses callers treat specially:** GitHub's `403` with an exhausted rate limit, GHCR's `401`/`403` as "not found", Open Library's `404` on an edition. They are returned to the caller through `also_return`, never raised and never swallowed. (Task 1, 3, 4, 2)
3. **A reply that is not JSON, or the wrong JSON shape:** `json_object` and `json_array` raise `OutboundReplyError(UNREADABLE)` for garbage, the other shape, and an empty body, never `JSONDecodeError`. (Task 1)
4. **Transport failures keep their detail:** a timeout, a size overrun and a refused address still reach the caller as `FAILED` with the original `OutboundFailure`, so GitHub can still map `TIMEOUT` to its own failure. (Task 1, 3)
5. **Cataas's extra checks survive:** an image content type and a non-empty body are still required after the helper, and the cat service address stays `admin_configured`. (Task 5)

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/src/app/shared_kernel/outbound_reply.py` (new) | `ReplyProblem`, `OutboundReplyError`, `checked_get`, `json_object`, `json_array` |
| `backend/tests/shared_kernel/test_outbound_reply.py` (new) | Unit tests of the helper over `InMemoryOutboundHttp` |
| `backend/src/app/modules/system/adapters/platform/release_failures.py` (new) | The one mapping from `OutboundReplyError` to `CheckFailure`, shared by the GitHub and GHCR callers |
| `github_release_provider.py`, `ghcr_published_image_provider.py` (modify) | Use the helper and the shared mapping |
| `cataas_picture_source.py` (modify) | Use the helper |
| `open_library_provider.py` (modify) | Use the helper |
| `backend/README.md`, `docs/DECISIONS.md` (modify) | Say callers read replies through `checked_get` |

---

### Task 1: The helper

**Files:**
- Create: `backend/src/app/shared_kernel/outbound_reply.py`
- Test: `backend/tests/shared_kernel/test_outbound_reply.py`

**Interfaces:**
- Consumes: `OutboundHttp`, `OutboundHttpError`, `OutboundFailure`, `OutboundResponse` (`shared_kernel/outbound_http.py`); `InfrastructureError` (`shared_kernel/errors.py`).
- Produces:
  - `class ReplyProblem(StrEnum)`: `FAILED`, `OFF_HOST`, `NOT_FOUND`, `RATE_LIMITED`, `SERVER_ERROR`, `REFUSED`, `UNREADABLE`.
  - `class OutboundReplyError(InfrastructureError)` with `problem: ReplyProblem`, `failure: OutboundFailure | None` (set only for `FAILED`), `status: int | None` (set for the status problems).
  - `async def checked_get(http: OutboundHttp, url: str, *, host: str | None, headers: Mapping[str, str] | None = None, params: Mapping[str, str | int] | None = None, max_bytes: int | None = None, admin_configured: bool = False, also_return: Collection[int] = ()) -> OutboundResponse`.
  - `def json_object(response: OutboundResponse) -> dict[str, object]` and `def json_array(response: OutboundResponse) -> list[object]`.

**Rules `checked_get` pins, in this order:** the request is made with the arguments passed straight through; an `OutboundHttpError` becomes `OutboundReplyError(FAILED, failure=exc.failure)`; when `host` is not `None` and `urlsplit(response.url).hostname != host` the problem is `OFF_HOST` (checked before the status, so another host's error page is `OFF_HOST`); a status in `also_return` is returned as is; 200 is returned; 404 is `NOT_FOUND`, 429 `RATE_LIMITED`, 500 and above `SERVER_ERROR`, anything else `REFUSED` (each with `status`).

- [ ] **Step 1: Write the failing tests** (`InMemoryOutboundHttp`, `reply(url, OutboundResponse(...))`):
  - `test_a_success_is_returned_and_the_arguments_are_passed_through`: asserts `http.requests[0]` has the same `headers`, `params`, `max_bytes` and `admin_configured`.
  - `test_a_transport_failure_keeps_its_detail` parametrised over every `OutboundFailure`: `problem is FAILED`, `failure` equals the original, `status is None`.
  - `test_a_reply_from_another_host_is_off_host_even_when_it_is_an_error_page`: status 503 from `evil.example` is `OFF_HOST`.
  - `test_no_host_means_any_host_is_accepted`: `host=None` and a reply from another host returns it (the GHCR blob case).
  - `test_each_status_has_its_problem` parametrised: 404 `NOT_FOUND`, 429 `RATE_LIMITED`, 500, 502, 503 `SERVER_ERROR`, 401, 403, 400, 204, 301 `REFUSED`, each with `status` set.
  - `test_a_status_the_caller_asked_for_is_returned` (`also_return={403, 404}` returns both; 429 still raises).
  - `test_json_object_reads_an_object` and a table for `json_object` raising `UNREADABLE` on `b""`, `b"<html>"`, `b"[]"`, `b"null"`, `b"3"`; the same for `json_array` with `b"{}"` raising.
- [ ] **Step 2: Run** `poe test-backend --mode agent -w 0 tests/shared_kernel/test_outbound_reply.py`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement** the types and functions as specified above; `json_*` catch `ValueError` from `json.loads` and check the shape.
- [ ] **Step 4: Run** the same command, then `poe lint-backend --mode agent`, `poe typecheck-backend --mode agent`. Expected: PASS, shared kernel coverage still 100% for the new file.
- [ ] **Step 5: Commit** `refactor: add one checked reply for outbound callers (#665)`.

---

### Task 2: Open Library onto the helper

**Files:** Modify `backend/src/app/modules/enrichment/adapters/providers/open_library_provider.py`.

**Interfaces:** Consumes `checked_get`, `json_object`, `OutboundReplyError`, `ReplyProblem` (Task 1). Produces the same public behaviour: `OpenLibraryProvider.search` and `fetch`, `ProviderUnavailableError` messages unchanged.

- [ ] **Step 1: Run the existing tests first:** `poe test-backend --mode agent -w 0 tests/modules/enrichment/adapters/test_open_library_provider.py`. Expected: PASS (64), the baseline.
- [ ] **Step 2: Refactor `_request` and `_body`.** `_request(path, params, *, missing_ok)` calls `checked_get(self._http, BASE_URL + path, host=_HOST, params=params, max_bytes=MAX_BODY_BYTES, also_return={404} if missing_ok else ())`, catching `OutboundReplyError`: `FAILED`, `RATE_LIMITED`, `SERVER_ERROR` give `ProviderUnavailableError(_UNREACHABLE)`; `OFF_HOST`, `REFUSED`, `NOT_FOUND`, `UNREADABLE` give `_UNREADABLE`. Keep the warning log with the failure kind or status and no query. `_body` becomes `json_object`.
- [ ] **Step 3: Run** the same tests. Expected: PASS (64), unedited. Then lint and typecheck.
- [ ] **Step 4: Commit** `refactor: read Open Library replies through the checked reply (#665)`.

---

### Task 3: GitHub releases onto the helper, with one shared failure mapping

**Files:**
- Create: `backend/src/app/modules/system/adapters/platform/release_failures.py`
- Modify: `backend/src/app/modules/system/adapters/platform/github_release_provider.py`
- Test: `backend/tests/modules/system/adapters/platform/test_release_failures.py` (new), existing `test_github_release_provider.py` (unedited)

**Interfaces:**
- Consumes: `OutboundReplyError`, `ReplyProblem`, `checked_get`, `json_array` (Task 1); `CheckFailure`, `ReleaseCheckError` (`system/domain/release.py`).
- Produces: `def check_failure(error: OutboundReplyError) -> CheckFailure` in `release_failures.py`: `FAILED` with `TIMEOUT` gives `TIMEOUT`, with `TOO_LARGE` or `INVALID_URL` gives `BAD_RESPONSE`, with any other failure `NETWORK`; `NOT_FOUND` gives `NOT_FOUND`; `RATE_LIMITED` gives `RATE_LIMITED`; `SERVER_ERROR` gives `NETWORK`; `OFF_HOST`, `REFUSED`, `UNREADABLE` give `BAD_RESPONSE`.

- [ ] **Step 1: Run the existing tests:** `poe test-backend --mode agent -w 0 tests/modules/system/adapters/platform/test_github_release_provider.py`. Expected: PASS, the baseline.
- [ ] **Step 2: Write the failing test** `test_release_failures.py`: one assertion per row of the table above, built from `OutboundReplyError`. Run it. Expected: FAIL (module not found).
- [ ] **Step 3: Implement** `check_failure`, then refactor `GitHubReleaseProvider.releases` to `checked_get(..., host=API_HOST, headers=..., params=..., max_bytes=MAX_BODY_BYTES, also_return={403})`, mapping `OutboundReplyError` through `check_failure`. A returned 403 is `RATE_LIMITED` when `x-ratelimit-remaining` is `"0"`, otherwise `BAD_RESPONSE` (as before). The body is read with `json_array`.
- [ ] **Step 4: Run** both test files and lint, typecheck. Expected: PASS, `test_github_release_provider.py` unedited.
- [ ] **Step 5: Commit** `refactor: read GitHub releases through the checked reply (#665)`.

---

### Task 4: GHCR onto the helper

**Files:** Modify `backend/src/app/modules/system/adapters/platform/ghcr_published_image_provider.py`; existing `test_ghcr_published_image_provider.py` (unedited).

**Interfaces:** Consumes `checked_get`, `json_object`, `OutboundReplyError` (Task 1) and `check_failure` (Task 3).

- [ ] **Step 1: Run the existing tests:** expected PASS (16), the baseline.
- [ ] **Step 2: Refactor `_get`, `_check_status` and `_document`.** `_get` calls `checked_get(..., host=None, also_return={401, 403}, headers=..., params=..., max_bytes=MAX_DOCUMENT_BYTES)` (no host, so the blob redirect is allowed); a returned 401 or 403 is `ReleaseCheckError(NOT_FOUND)`; any `OutboundReplyError` goes through `check_failure`. `_document` becomes `json_object` through the same mapping. Delete the now-unused `_FAILURES` and `_check_status`.
- [ ] **Step 3: Run** the GHCR tests, then the whole `tests/modules/system`. Expected: PASS, unedited.
- [ ] **Step 4: Commit** `refactor: read GHCR replies through the checked reply (#665)`.

---

### Task 5: The cat service onto the helper

**Files:** Modify `backend/src/app/modules/identity/adapters/cats/cataas_picture_source.py`; existing `test_cataas_picture_source.py` (unedited).

**Interfaces:** Consumes `checked_get`, `OutboundReplyError` (Task 1).

- [ ] **Step 1: Run the existing tests:** expected PASS (10), the baseline.
- [ ] **Step 2: Refactor `fetch`.** Call `checked_get(self._http, url, host=self._host, headers={"Accept": "image/*"}, max_bytes=MAX_AVATAR_BYTES, admin_configured=True)`; any `OutboundReplyError` logs at info level with the problem name and status (never the address's query) and raises `CatServiceUnavailableError(_UNAVAILABLE)`; after it returns, still require an `image/` content type and a non-empty body (log and raise as before). `_usable` shrinks to those two checks.
- [ ] **Step 3: Run** the cat tests and `tests/modules/identity`. Expected: PASS, unedited.
- [ ] **Step 4: Commit** `refactor: read the cat service reply through the checked reply (#665)`.

---

### Task 6: Say so, and the gate

**Files:** Modify `backend/README.md` ("Outbound web requests" section), `docs/DECISIONS.md`.

- [ ] **Step 1: README:** add a sentence to the Outbound section that a caller reads a reply through `checked_get` and `json_object` / `json_array` (`shared_kernel/outbound_reply.py`) and maps `OutboundReplyError` onto its own errors, never re-implementing the host, status and JSON checks.
- [ ] **Step 2: DECISIONS entry** "Outbound callers read replies through one checked get": the four callers each repeated the same transport-failure mapping, host check, status classification and JSON parse; the helper does them in one order (transport, host, status, JSON) and raises a neutral `ReplyProblem`; the host check is optional because GHCR serves blobs from another host; `also_return` keeps the statuses a caller treats specially (GitHub's exhausted-rate-limit 403, GHCR's 401 and 403, Open Library's 404) in the caller; logging stays in the caller, so no query is logged by the helper.
- [ ] **Step 3: Run the full gate:** `poe lint-backend --mode agent`, `poe typecheck-backend --mode agent`, `poe coverage --mode agent`. Expected: all pass, shared kernel 100%.
- [ ] **Step 4: Commit** `docs: callers read outbound replies through the checked reply (#665)`; open the PR (plain body, no markers, no milestone, "Part of #665").

---

## Self-Review

- **Spec coverage:** the duplicated pieces named in the request (get-and-map, host check, status classification, JSON parse) are each in the helper (Task 1) and used by each caller (Tasks 2 to 5); behaviour is held by the unedited existing tests; the one place the callers genuinely differ (GHCR's missing host check, GitHub's 403, GHCR's 401 and 403) is a parameter, not a special case in the helper.
- **Types:** `ReplyProblem` members, `OutboundReplyError.failure` and `.status`, and `check_failure` (Task 3) are used with those names in Tasks 2 to 5.
- **Proportion:** four callers lose roughly 25 to 45 lines each and gain one shared 60-line helper and one shared 30-line mapping; the plan is longer than the diff it pins because the behaviour must stay identical.

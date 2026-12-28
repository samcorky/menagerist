"""The cache and the throttle around any enrichment source."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, NoReturn
from unittest.mock import AsyncMock

import pytest
import time_machine

from app.modules.enrichment.adapters.persistence.in_memory_source_health_log import (
    InMemorySourceHealthLog,
)
from app.modules.enrichment.adapters.persistence.short_lived_source_health_log import (
    ShortLivedSourceHealthLog,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.cached_provider import (
    CachedProvider,
    _address,
    cache_namespace,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
    UnknownRecordKindError,
)
from app.modules.enrichment.domain.provider import (
    Candidate,
    EnrichedRecord,
    ProviderImage,
    ProviderInfo,
    ProviderPolicy,
    RecordKind,
    RegionalRelease,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import NotFoundError
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    JsonValue,
    ShortLivedStoreError,
    WindowCount,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from app.modules.enrichment.ports.source_health_log import SourceHealthLog

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
INFO = ProviderInfo(
    key="demo", label="Demo", kinds=(RecordKind(key="book", label="Books"),)
)
RECORDS: dict[str, Mapping[str, tuple[str, Mapping[str, Any]]]] = {
    "book": {
        "B1": ("Dune", {"pages": 412, "subjects": ["sf"]}),
        "B2": ("Dune Messiah", {"pages": 256}),
    }
}


def policy(*, hours: int = 24, per_second: int = 5) -> ProviderPolicy:
    """A source's policy."""
    return ProviderPolicy(
        cache_ttl=timedelta(hours=hours), lookups_per_second=per_second
    )


class Recording(InMemoryShortLivedStore):
    """A store that remembers what it was asked to hold."""

    def __init__(self) -> None:
        super().__init__()
        self.puts: list[tuple[str, str]] = []

    async def put(
        self, namespace: str, key: str, value: JsonValue, *, ttl: timedelta
    ) -> None:
        """Remember the address, then store."""
        self.puts.append((namespace, key))
        await super().put(namespace, key, value, ttl=ttl)


class Down:
    """A store that cannot be reached."""

    async def get(self, namespace: str, key: str) -> NoReturn:
        """Fail."""
        raise ShortLivedStoreError

    async def put(self, *args: object, **kwargs: object) -> NoReturn:
        """Fail."""
        raise ShortLivedStoreError

    async def hit(self, *args: object, **kwargs: object) -> NoReturn:
        """Fail."""
        raise ShortLivedStoreError


class Crowded:
    """A store that says the source has been asked too often, for a long while yet."""

    async def get(self, namespace: str, key: str) -> None:
        """Nothing cached."""
        return None

    async def put(self, *args: object, **kwargs: object) -> None:
        """Keep nothing."""
        return None

    async def hit(self, *args: object, **kwargs: object) -> WindowCount:
        """Always over the rate."""
        return WindowCount(count=99, resets_in=timedelta(seconds=7.2))


def build(
    store: Any = None,  # noqa: ANN401
    *,
    the_policy: ProviderPolicy | None = None,
    health: SourceHealthLog | None = None,
) -> tuple[CachedProvider, InMemoryEnrichmentProvider]:
    """A cached provider over an in-memory source."""
    inner = InMemoryEnrichmentProvider(INFO, RECORDS)
    settings = InMemoryProviderSettings(["demo"])
    settings.default_policy = the_policy or policy()
    cached = CachedProvider(
        inner,
        store or InMemoryShortLivedStore(),
        settings,
        health or InMemorySourceHealthLog(),
    )
    return cached, inner


async def test_the_same_search_is_answered_from_the_cache() -> None:
    """A repeated lookup does not contact the source again."""
    cached, inner = build()

    first = await cached.search("book", "dune")
    second = await cached.search("book", "dune")

    assert (
        first
        == second
        == [
            Candidate(external_id="B1", title="Dune"),
            Candidate(external_id="B2", title="Dune Messiah"),
        ]
    )
    assert inner.calls == 1


async def test_a_cached_record_keeps_what_differs_by_region() -> None:
    """A release per region and a region's title and cover come back as they were."""
    cached, inner = build()
    inner.releases["B1"] = (
        RegionalRelease(region="japan", date="1965-08-01"),
        RegionalRelease(region="europe", date="1966-01-01", platform="Hardback"),
    )

    first = await cached.fetch("book", "B1")
    again = await cached.fetch("book", "B1")

    assert first.releases == again.releases == inner.releases["B1"]
    assert inner.calls == 1


async def test_a_cached_search_keeps_each_detail_line() -> None:
    """What the source said about each result comes back from the cache as it was."""
    cached, inner = build()
    detailed = [
        Candidate(
            external_id="B1",
            title="Dune",
            details=("Frank Herbert · 1965", "Chilton", "ISBN 9780441172719"),
            image="9705237",
            url="https://openlibrary.org/books/B1",
        )
    ]
    inner.search = AsyncMock(return_value=detailed)  # type: ignore[method-assign]

    first = await cached.search("book", "dune")
    second = await cached.search("book", "dune")

    assert first == second == detailed
    assert inner.search.await_count == 1


async def test_a_picture_is_passed_on_each_time_and_never_counted_or_kept() -> None:
    """It is not a lookup: the browser keeps it, and the route has its own allowance."""
    store = Recording()
    cached, inner = build(store, the_policy=policy(per_second=1))
    inner.images["9705237"] = ProviderImage(content_type="image/jpeg", data=b"jpeg")

    first = await cached.image("9705237")
    second = await cached.image("9705237")

    assert first == second == ProviderImage(content_type="image/jpeg", data=b"jpeg")
    assert store.puts == []
    assert inner.calls == 2
    with pytest.raises(NotFoundError):
        await cached.image("missing")


async def test_a_search_stored_in_an_older_shape_is_asked_again() -> None:
    """An entry without detail lines is not served; the source is asked afresh."""
    store = InMemoryShortLivedStore()
    cached, inner = build(store)
    await store.put(
        cache_namespace("demo"),
        _address("", "search", "book", "dune", 10),
        [{"external_id": "B1", "title": "Dune", "subtitle": "1965"}],
        ttl=timedelta(hours=1),
    )

    found = await cached.search("book", "dune")

    assert [c.external_id for c in found] == ["B1", "B2"]
    assert inner.calls == 1


async def test_a_stored_search_with_a_detail_that_is_not_text_is_asked_again() -> None:
    """A damaged entry is never served; the source is asked afresh."""
    store = InMemoryShortLivedStore()
    cached, inner = build(store)
    await store.put(
        cache_namespace("demo"),
        _address("", "search", "book", "dune", 10),
        [{"external_id": "B1", "title": "Dune", "details": ["1965", 7]}],
        ttl=timedelta(hours=1),
    )

    found = await cached.search("book", "dune")

    assert [c.external_id for c in found] == ["B1", "B2"]
    assert inner.calls == 1


async def test_case_and_spacing_do_not_make_a_new_search() -> None:
    """The person's tidying of the text is not a different question."""
    cached, inner = build()

    await cached.search("book", "dune messiah")
    await cached.search("book", "  Dune   MESSIAH ")

    assert inner.calls == 1


async def test_a_different_question_is_a_different_entry() -> None:
    """Text, kind, limit and offset each make a separate entry."""
    cached, inner = build()

    await cached.search("book", "dune")
    await cached.search("book", "dune", limit=1)
    await cached.search("book", "dune", offset=5)
    await cached.search("book", "messiah")

    assert inner.calls == 4


async def test_a_later_window_is_passed_on_and_kept_on_its_own() -> None:
    """Asking again for the same later window is answered from the cache."""
    cached, inner = build()

    first = await cached.search("book", "dune", limit=1, offset=1)
    again = await cached.search("book", "dune", limit=1, offset=1)

    assert first == again
    assert inner.calls == 1


async def test_a_fetched_record_is_cached_with_its_fields() -> None:
    """The record comes back whole from the cache, dated when the source was asked."""
    cached, inner = build()
    with time_machine.travel(NOW, tick=False) as clock:
        first = await cached.fetch("book", "B1")
        clock.shift(timedelta(minutes=30))
        second = await cached.fetch("book", "B1")

    assert (
        first
        == second
        == EnrichedRecord(
            external_id="B1",
            kind="book",
            fields={"pages": 412, "subjects": ["sf"]},
            read_at=NOW,
        )
    )
    assert inner.calls == 1


async def test_asking_afresh_passes_the_cache_by_and_keeps_the_answer() -> None:
    """The source is asked even with a copy held, and the next fetch has the new one."""
    cached, inner = build()
    with time_machine.travel(NOW, tick=False) as clock:
        await cached.fetch("book", "B1")
        clock.shift(timedelta(minutes=30))
        fresh = await cached.fetch_afresh("book", "B1")
        again = await cached.fetch("book", "B1")

    assert fresh.read_at == again.read_at == NOW + timedelta(minutes=30)
    assert inner.calls == 2


async def test_a_lookup_is_forgotten_after_the_cache_lifetime() -> None:
    """After the hours the administrator set, the source is asked again."""
    cached, inner = build(the_policy=policy(hours=2))
    with time_machine.travel(NOW, tick=False) as clock:
        await cached.search("book", "dune")
        clock.shift(timedelta(hours=1))
        await cached.search("book", "dune")
        clock.shift(timedelta(hours=2))
        await cached.search("book", "dune")

    assert inner.calls == 2


async def test_zero_hours_turns_the_cache_off() -> None:
    """Nothing is kept, so every lookup goes to the source."""
    cached, inner = build(the_policy=policy(hours=0))

    await cached.search("book", "dune")
    await cached.search("book", "dune")

    assert inner.calls == 2


async def test_a_failure_is_not_cached() -> None:
    """The next try asks the source again."""
    cached, inner = build()

    async def fails(*args: object, **kwargs: object) -> NoReturn:
        raise ProviderUnavailableError

    original = inner.search
    inner.search = fails  # type: ignore[method-assign]
    with pytest.raises(ProviderUnavailableError):
        await cached.search("book", "dune")
    inner.search = original  # type: ignore[method-assign]

    assert await cached.search("book", "dune")
    assert inner.calls == 1


async def test_an_unknown_kind_still_says_so() -> None:
    """Errors from the source pass through unchanged."""
    cached, _ = build()

    with pytest.raises(UnknownRecordKindError):
        await cached.search("movie", "dune")


async def test_what_was_searched_for_is_not_kept_in_the_open() -> None:
    """The entry's address is a digest, so the person's text is not a key."""
    store = Recording()
    cached, _ = build(store)

    await cached.search("book", "my private diary")

    assert store.puts
    for namespace, key in store.puts:
        assert "diary" not in f"{namespace}{key}"
    assert {namespace for namespace, _ in store.puts} == {"enrichment:demo"}


async def test_the_source_is_not_asked_faster_than_its_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Past the rate, a lookup waits for the next second and then goes ahead."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.shift(timedelta(seconds=seconds))

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    cached, inner = build(the_policy=policy(per_second=2))
    with time_machine.travel(NOW, tick=False) as clock:
        for text in ("a", "b", "c"):
            await cached.search("book", text)

    assert inner.calls == 3
    assert len(slept) == 1
    assert 0 < slept[0] <= 1


async def test_lookups_sent_together_queue_for_a_source_held_to_one_a_second(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A screen that searches every kind at once is served one lookup a second."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.shift(timedelta(seconds=seconds))

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    cached, inner = build(the_policy=policy(per_second=1))
    with time_machine.travel(NOW, tick=False) as clock:
        answers = await asyncio.gather(
            cached.search("book", "a"),
            cached.search("book", "b"),
            cached.search("book", "c"),
        )

    assert len(answers) == 3
    assert inner.calls == 3
    # Two of them waited, the second for one second and the third for two.
    assert 2 <= len(slept) <= 3


async def test_a_lookup_answered_from_the_cache_costs_the_source_nothing() -> None:
    """Only a real call counts against the rate."""
    cached, inner = build(the_policy=policy(per_second=1))

    for _ in range(5):
        await cached.search("book", "dune")

    assert inner.calls == 1


async def test_a_source_that_is_too_busy_says_when_to_try_again() -> None:
    """A long wait is not slept through; the caller is told how long."""
    cached, inner = build(Crowded())

    with pytest.raises(ProviderBusyError) as caught:
        await cached.search("book", "dune")

    assert caught.value.retry_after == 8
    assert inner.calls == 0


async def test_a_store_that_is_down_does_not_stop_a_lookup() -> None:
    """Without the store the source is asked directly, still at its rate."""
    cached, inner = build(Down(), the_policy=policy(per_second=1))

    assert await cached.search("book", "dune")
    assert inner.calls == 1


async def test_the_provider_reports_what_it_wraps() -> None:
    """Callers see the wrapped provider's own info."""
    cached, _ = build()

    assert cached.info is INFO


async def test_a_call_that_goes_out_records_a_success() -> None:
    """The source's health hears of each real call, and not of cached answers."""
    health = InMemorySourceHealthLog()
    cached, _inner = build(health=health)

    await cached.search("book", "dune")
    await cached.search("book", "dune")

    recorded = await health.read("demo")
    assert recorded.last_success_at is not None
    assert recorded.failure_streak == 0


async def test_a_failed_call_records_why_and_still_fails() -> None:
    """The kind of failure is kept, and the caller still sees the error."""
    health = InMemorySourceHealthLog()
    cached, inner = build(health=health)

    async def fails(*args: object, **kwargs: object) -> NoReturn:
        raise ProviderUnavailableError(failure=SourceFailure.RATE_LIMITED)

    inner.fetch = fails  # type: ignore[method-assign]
    for _ in range(2):
        with pytest.raises(ProviderUnavailableError):
            await cached.fetch("book", "OL1M")

    recorded = await health.read("demo")
    assert recorded.last_failure is SourceFailure.RATE_LIMITED
    assert recorded.failure_streak == 2
    assert recorded.last_success_at is None


def test_the_wrapper_passes_on_whether_the_source_has_its_key() -> None:
    """The Status page asks the wrapped source, never a stored key."""
    assert build()[0].has_api_key is False


async def test_a_cached_record_keeps_its_shared_identifiers() -> None:
    """A record answered from the cache still says what other sources call it."""
    cached, inner = build()
    first_id = next(iter(RECORDS["book"]))
    inner.identifiers = {first_id: ("isbn:9780441172719",)}

    await cached.fetch("book", first_id)
    again = await cached.fetch("book", first_id)

    assert inner.calls == 1
    assert again.identifiers == ("isbn:9780441172719",)


async def test_a_cached_search_keeps_each_results_shared_identifiers() -> None:
    """A search answered from the cache still recognises items matched elsewhere."""
    cached, inner = build()
    inner.identifiers = {"B1": ("isbn:9780441172719",)}

    await cached.search("book", "dune")
    again = await cached.search("book", "dune")

    assert inner.calls == 1
    assert {c.external_id: c.identifiers for c in again}["B1"] == (
        "isbn:9780441172719",
    )


def with_page(inner: InMemoryEnrichmentProvider) -> SourceRecord:
    """Give B1 a summary and a group of linked records; return the page it makes."""
    inner.summaries["B1"] = "A desert planet."
    inner.related["B1"] = (
        RelatedRecords(
            key="more_by",
            label="More by Frank Herbert",
            kind="book",
            records=(
                Candidate(
                    external_id="B2",
                    title="Dune Messiah",
                    details=("1969",),
                    image="b2",
                    url="https://example.org/B2",
                    identifiers=("isbn:9780441172696",),
                    link_detail="The second book",
                ),
            ),
        ),
    )
    return SourceRecord(
        record=Candidate(external_id="B1", title="Dune"),
        summary="A desert planet.",
        related=inner.related["B1"],
    )


async def test_a_record_s_page_is_cached_with_what_is_linked_to_it() -> None:
    """The page comes back whole from the cache, its linked groups included."""
    cached, inner = build()
    expected = with_page(inner)

    first = await cached.record("book", "B1")
    second = await cached.record("book", "B1")

    assert first == second == expected
    assert inner.calls == 1


async def test_a_record_s_page_stored_in_another_shape_is_asked_again() -> None:
    """An entry that is not a page is not trusted: the source is asked."""
    store = InMemoryShortLivedStore()
    cached, inner = build(store)
    expected = with_page(inner)
    await store.put(
        cache_namespace("demo"),
        _address("", "record", "book", "B1", None),
        {"record": {"title": 5}},
        ttl=timedelta(hours=1),
    )

    assert await cached.record("book", "B1") == expected
    assert inner.calls == 1


async def test_a_record_s_page_that_is_missing_is_not_cached() -> None:
    """A record the source does not have stays not found, and is asked again."""
    cached, inner = build()

    for _ in range(2):
        with pytest.raises(NotFoundError):
            await cached.record("book", "B9")
    assert inner.calls == 2


def refuse(inner: InMemoryEnrichmentProvider, seconds: int | None) -> list[str]:
    """Make the source refuse every call, asking for `seconds`; list what reached it."""
    asked: list[str] = []

    async def refused(name: str) -> NoReturn:
        asked.append(name)
        raise ProviderUnavailableError(
            failure=SourceFailure.RATE_LIMITED, retry_after=seconds
        )

    inner.search = lambda *a, **k: refused("search")  # type: ignore[method-assign]
    inner.fetch = lambda *a, **k: refused("fetch")  # type: ignore[method-assign]
    inner.record = lambda *a, **k: refused("record")  # type: ignore[method-assign]
    return asked


async def test_a_picture_is_served_while_the_source_has_asked_for_quiet() -> None:
    """Pictures come from another service than lookups, so a pause is not theirs."""
    with time_machine.travel(NOW, tick=False):
        cached, inner = build()
        refuse(inner, 60)
        inner.images["9705237"] = ProviderImage(content_type="image/jpeg", data=b"j")
        inner.large_images["9705237"] = ProviderImage(
            content_type="image/jpeg", data=b"J"
        )
        with pytest.raises(ProviderUnavailableError):
            await cached.search("book", "dune")

        assert (await cached.image("9705237")).data == b"j"
        assert (await cached.large_image("9705237")).data == b"J"


async def test_a_picture_that_cannot_be_fetched_does_not_pause_lookups() -> None:
    """A cover failing says nothing about the source's lookups."""
    cached, inner = build()

    async def fails(*args: object, **kwargs: object) -> NoReturn:
        raise ProviderUnavailableError(
            failure=SourceFailure.UNREACHABLE, retry_after=30
        )

    inner.image = fails  # type: ignore[method-assign]
    with pytest.raises(ProviderUnavailableError):
        await cached.image("cover")

    assert await cached.search("book", "dune")


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.search("book", "dune"),
        lambda c: c.fetch("book", "B1"),
        lambda c: c.record("book", "B1"),
    ],
    ids=["search", "fetch", "record"],
)
async def test_a_source_that_asked_for_time_is_sent_nothing_until_it_is_up(
    call: Callable[[CachedProvider], Awaitable[object]],
) -> None:
    """Every kind of request waits, and the caller is told for how long."""
    with time_machine.travel(NOW, tick=False) as clock:
        cached, inner = build()
        asked = refuse(inner, 60)
        with pytest.raises(ProviderUnavailableError):
            await call(cached)

        clock.shift(timedelta(seconds=20))
        with pytest.raises(ProviderBusyError) as held:
            await call(cached)

        assert held.value.retry_after == 40
        assert len(asked) == 1

        clock.shift(timedelta(seconds=41))
        with pytest.raises(ProviderUnavailableError):
            await call(cached)
        assert len(asked) == 2


async def test_a_source_that_says_none_is_left_is_given_that_long() -> None:
    """The lookup that used the last of it succeeds; the next one waits."""

    class _Counted(InMemoryEnrichmentProvider):
        def take_wait(self) -> int | None:
            return 60

    with time_machine.travel(NOW, tick=False):
        inner = _Counted(INFO, RECORDS)
        cached = CachedProvider(
            inner,
            InMemoryShortLivedStore(),
            InMemoryProviderSettings(["demo"]),
            InMemorySourceHealthLog(),
        )
        assert await cached.search("book", "dune")

        with pytest.raises(ProviderBusyError) as held:
            await cached.search("book", "emma")

        assert held.value.retry_after == 60


async def test_another_worker_waits_too() -> None:
    """The pause is shared, not kept by the process that was refused."""
    store = InMemoryShortLivedStore()
    health = ShortLivedSourceHealthLog(store)
    first, refused = build(store, health=health)
    second, other = build(store, health=health)
    refuse(refused, 60)
    with pytest.raises(ProviderUnavailableError):
        await first.search("book", "dune")

    with pytest.raises(ProviderBusyError):
        await second.search("book", "emma")

    assert other.calls == 0


async def test_a_pause_is_still_kept_when_the_store_is_down() -> None:
    """The process that was refused remembers by itself."""
    down: Any = Down()
    cached, inner = build(down, health=ShortLivedSourceHealthLog(down))
    asked = refuse(inner, 60)
    with pytest.raises(ProviderUnavailableError):
        await cached.search("book", "dune")

    with pytest.raises(ProviderBusyError):
        await cached.search("book", "dune")

    assert len(asked) == 1


async def test_remembered_answers_are_still_given_during_a_pause() -> None:
    """Waiting stops requests, not what is already known."""
    cached, inner = build()
    first = await cached.search("book", "dune")
    refuse(inner, 60)
    with pytest.raises(ProviderUnavailableError):
        await cached.fetch("book", "B1")

    assert await cached.search("book", "dune") == first


async def test_a_source_cannot_ask_for_longer_than_an_hour() -> None:
    """A very long or mistaken header does not switch a source off for days."""
    with time_machine.travel(NOW, tick=False):
        cached, inner = build()
        refuse(inner, 10**9)
        with pytest.raises(ProviderUnavailableError):
            await cached.search("book", "dune")

        with pytest.raises(ProviderBusyError) as held:
            await cached.search("book", "dune")

    assert held.value.retry_after == 3600


async def test_a_refusal_that_names_no_time_holds_nothing_back() -> None:
    """Without the header the next lookup is sent as before."""
    cached, inner = build()
    asked = refuse(inner, None)
    for _ in range(2):
        with pytest.raises(ProviderUnavailableError):
            await cached.search("book", "dune")

    assert len(asked) == 2


async def test_a_lookup_by_shared_id_is_cached_and_waits_its_turn() -> None:
    """The same ids in any order are one lookup, and a pause holds it back."""
    cached, inner = build()
    inner.identifiers["B1"] = ("isbn:9780441172719",)
    ids = ("isbn:9780441172719", "olwork:OL1W")

    first = await cached.find("book", ids)
    second = await cached.find("book", tuple(reversed(ids)))

    assert [c.external_id for c in first] == ["B1"]
    assert first == second
    assert inner.calls == 1
    refuse(inner, 60)
    inner.find = inner.search  # type: ignore[assignment]
    with pytest.raises(ProviderUnavailableError):
        await cached.search("book", "other")
    with pytest.raises(ProviderBusyError):
        await cached.find("book", ("isbn:9780000000002",))


async def test_a_large_picture_is_passed_on_and_never_counted_or_kept() -> None:
    """Like the small one, it is not a lookup and is not stored here."""
    store = Recording()
    cached, inner = build(store, the_policy=policy(per_second=1))
    inner.images["9705237"] = ProviderImage(content_type="image/jpeg", data=b"small")
    inner.large_images["9705237"] = ProviderImage(
        content_type="image/jpeg", data=b"large"
    )

    first = await cached.large_image("9705237")
    second = await cached.large_image("9705237")

    assert first == second == ProviderImage(content_type="image/jpeg", data=b"large")
    assert store.puts == []
    with pytest.raises(NotFoundError):
        await cached.large_image("missing")


async def test_a_provider_with_no_large_picture_gives_the_small_one() -> None:
    """The in-memory provider falls back to the picture it holds under the reference."""
    cached, inner = build(Recording())
    inner.images["abc"] = ProviderImage(content_type="image/png", data=b"small")

    assert (await cached.large_image("abc")).data == b"small"


async def test_a_cached_record_keeps_its_picture() -> None:
    """A record answered from the cache still says which picture it has."""
    cached, inner = build()
    first_id = next(iter(RECORDS["book"]))
    inner.images[first_id] = ProviderImage(content_type="image/jpeg", data=b"x")

    await cached.fetch("book", first_id)
    again = await cached.fetch("book", first_id)

    assert inner.calls == 1
    assert again.image == first_id


@pytest.mark.parametrize(("forget", "asked"), [(True, 2), (False, 1)])
async def test_an_upgrade_asks_again_unless_told_to_keep(
    forget: bool, asked: int
) -> None:
    """A new version may read something the old one did not keep."""
    inner = InMemoryEnrichmentProvider(INFO, RECORDS)
    settings = InMemoryProviderSettings(["demo"])
    settings.default_policy = replace(policy(), forget_on_upgrade=forget)
    store = InMemoryShortLivedStore()

    def running(version: str) -> CachedProvider:
        health = InMemorySourceHealthLog()
        return CachedProvider(inner, store, settings, health, version=version)

    await running("1").fetch("book", "B1")
    await running("1").fetch("book", "B1")
    await running("2").fetch("book", "B1")

    assert inner.calls == asked

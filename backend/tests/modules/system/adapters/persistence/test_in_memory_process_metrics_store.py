from datetime import UTC, datetime, timedelta

from app.modules.system.adapters.persistence.in_memory_process_metrics_store import (
    InMemoryProcessMetricsStore,
)
from app.modules.system.domain.metrics import RETIRED_PROCESS

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


async def test_it_behaves_as_the_database_store_does() -> None:
    """Saved, read by age with the retired entry, found stale, and removed."""
    store = InMemoryProcessMetricsStore()
    await store.save("web-old", (), NOW - timedelta(hours=1))
    await store.save(RETIRED_PROCESS, (), NOW - timedelta(days=1))
    await store.save("web-new", (), NOW)

    assert await store.get("absent") == ()
    assert len(await store.written_since(NOW, also=RETIRED_PROCESS)) == 2
    stale = await store.written_before(NOW, keep=RETIRED_PROCESS)
    assert list(stale) == ["web-old"]
    await store.remove(stale)
    assert set(store.entries) == {RETIRED_PROCESS, "web-new"}

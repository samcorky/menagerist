from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from app.modules.enrichment.domain.combined_review import CombinedRow, Offer, Outcome
from app.modules.enrichment.domain.conversion import TargetKind
from app.shared_kernel.three_way import FieldStatus

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.application.apply_all_sources import (
        ApplyAllSources,
        ApplyAllSourcesCommand,
    )
    from app.modules.enrichment.application.review_all_sources import (
        ReviewAllSources,
        ReviewAllSourcesQuery,
    )
    from app.shared_kernel.actor import Actor

from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind

FILMS = ProviderInfo(
    key="films",
    label="Film database",
    needs_api_key=True,
    kinds=(
        RecordKind(key="movie", label="Movies"),
        RecordKind(key="person", label="People"),
    ),
)
BOOKS = ProviderInfo(
    key="books", label="Book database", kinds=(RecordKind(key="book", label="Books"),)
)


@pytest.fixture
def films() -> InMemoryEnrichmentProvider:
    """A film provider with two movies and one person."""
    return InMemoryEnrichmentProvider(
        FILMS,
        {
            "movie": {
                "m1": ("The Matrix", {"year": 1999}),
                "m2": ("The Matrix Reloaded", {"year": 2003}),
            },
            "person": {"p1": ("Keanu Reeves", {"born": 1964})},
        },
    )


@pytest.fixture
def books() -> InMemoryEnrichmentProvider:
    """A book provider with one book."""
    return InMemoryEnrichmentProvider(BOOKS, {"book": {"b1": ("Dune", {"pages": 412})}})


VERSION = datetime(2026, 12, 5, 12, tzinfo=UTC)


def _row(target: str, *, ticked: bool = True, source: str = "films") -> CombinedRow:
    """A row a review offers from one source, ticked or not."""
    return CombinedRow(
        target=target,
        target_kind=TargetKind.TEXT,
        current=None,
        outcome=Outcome.ONLY,
        offers=(Offer(provider=source, source_field=target, value="v"),),
        proposed="v",
        chosen_from=(source,),
        status=FieldStatus.NEW if ticked else FieldStatus.CONFLICT,
        ticked=ticked,
    )


class StubReview:
    """Answers each item's review from `rows`, or raises what `errors` holds."""

    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, list[CombinedRow]] = {}
        self.errors: dict[uuid.UUID, Exception] = {}
        self.asked: list[uuid.UUID] = []

    async def handle(
        self, query: ReviewAllSourcesQuery, actor: Actor
    ) -> SimpleNamespace:
        """Return `rows` for the item with the version the apply is checked against."""
        self.asked.append(query.item_id)
        if query.item_id in self.errors:
            raise self.errors[query.item_id]
        return SimpleNamespace(rows=self.rows.get(query.item_id, []), version=VERSION)

    def as_use_case(self) -> ReviewAllSources:
        """This, as the type the use case takes."""
        return cast("ReviewAllSources", self)


class StubApply:
    """Records each write, or raises what `errors` holds."""

    def __init__(self) -> None:
        self.errors: dict[uuid.UUID, Exception] = {}
        self.commands: list[ApplyAllSourcesCommand] = []

    async def handle(
        self, command: ApplyAllSourcesCommand, actor: Actor
    ) -> SimpleNamespace:
        """Say every field asked for was written."""
        self.commands.append(command)
        if command.item_id in self.errors:
            raise self.errors[command.item_id]
        return SimpleNamespace(applied=[f.target for f in command.fields])

    def as_use_case(self) -> ApplyAllSources:
        """This, as the type the use case takes."""
        return cast("ApplyAllSources", self)


RowFactory = Callable[..., CombinedRow]


@pytest.fixture
def fill_row() -> RowFactory:
    """Make a row a review offers from one source, ticked or not."""
    return _row


@pytest.fixture
def review_stub() -> StubReview:
    """A review answered from a script."""
    return StubReview()


@pytest.fixture
def apply_stub() -> StubApply:
    """An apply that records each write."""
    return StubApply()

"""In-memory `TypeSourceTarget`."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.modules.examples.domain.pack import PackSource
    from app.shared_kernel.actor import Actor


class InMemoryTypeSourceTarget:
    """Keep each type's sources in a dictionary."""

    def __init__(self) -> None:
        """Start with no type having a source."""
        self.sources: dict[uuid.UUID, tuple[PackSource, ...]] = {}

    async def add(
        self, type_id: uuid.UUID, sources: Sequence[PackSource], actor: Actor
    ) -> None:
        """Keep `sources` for the type, unless it already has some."""
        self.sources.setdefault(type_id, tuple(sources))

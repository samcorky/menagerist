"""Where an installed pack's item types are told which sources fill them in."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.modules.examples.domain.pack import PackSource
    from app.shared_kernel.actor import Actor


class TypeSourceTarget(Protocol):
    """Give item types their sources."""

    async def add(
        self, type_id: uuid.UUID, sources: Sequence[PackSource], actor: Actor
    ) -> None:
        """Give the type `sources`, unless it already has some.

        A source this server does not have is skipped, and nothing here ever fails
        an install: the types work without their sources.
        """
        ...

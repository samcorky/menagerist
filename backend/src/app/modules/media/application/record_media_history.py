"""Writing a change to an item's files into its history, with the change."""

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.media.domain.media_history import MediaChange, Origin
    from app.modules.media.ports.unit_of_work import MediaRepos
    from app.shared_kernel.actor import Actor


async def record_media(
    repos: MediaRepos,
    actor: Actor,
    change: MediaChange,
    origin: Origin | None = None,
) -> None:
    """Add the entry in the same unit of work, where history is kept at all.

    `origin` is given by an undo, so the entry says what it puts back.
    """
    if repos.history is not None:
        await repos.history.record(
            change if origin is None else replace(change, origin=origin), actor
        )

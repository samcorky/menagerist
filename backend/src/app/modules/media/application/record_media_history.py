"""Writing a change to an item's files into its history, with the change."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.media.domain.media_history import MediaChange
    from app.modules.media.ports.unit_of_work import MediaRepos
    from app.shared_kernel.actor import Actor


async def record_media(repos: MediaRepos, actor: Actor, change: MediaChange) -> None:
    """Add the entry in the same unit of work, where history is kept at all."""
    if repos.history is not None:
        await repos.history.record(change, actor)

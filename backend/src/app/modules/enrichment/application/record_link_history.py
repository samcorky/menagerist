"""Writing a change to an item's link into its history, with the change."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.enrichment.domain.link_history import LinkChange
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.actor import Actor


async def record_link(
    repos: EnrichmentRepos, actor: Actor, change: LinkChange | None
) -> None:
    """Add the entry in the same unit of work, where history is kept at all.

    A `None` change, which is a link that held the same, adds nothing.
    """
    if change is not None and repos.history is not None:
        await repos.history.record(change, actor)

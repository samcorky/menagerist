"""What a source found for an item, cut to the records that may be offered for it.

Every screen that finds a record to link an item to goes through this, so they offer
the same records: the item page's possible matches (`FindPossibleMatches`) and the
search in the find and link dialogs (`ListSourceRecords` for an item).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.modules.enrichment.application.candidate_identifiers import with_identifiers
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.name_match import contradicts

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from app.modules.enrichment.domain.provider import Candidate
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
    from app.shared_kernel.content_filter import ContentFilter


@dataclass(frozen=True, kw_only=True)
class ItemCandidates:
    """An item's links and the records ruled out for it, read once for every source."""

    links: tuple[EnrichmentLink, ...]
    ruled_out: frozenset[tuple[str, str]]

    @classmethod
    async def load(
        cls, repos: EnrichmentRepos, item_id: uuid.UUID, scope: ContentFilter
    ) -> ItemCandidates:
        """Read the item's links and rejections."""
        links = await repos.links.list_for_item(item_id, scope=scope)
        rejections = await repos.rejections.list_for_item(item_id, scope=scope)
        return cls(
            links=tuple(links),
            ruled_out=frozenset((r.provider, r.external_id) for r in rejections),
        )

    @property
    def known(self) -> set[str]:
        """The ids the item's links state."""
        return {identifier for link in self.links for identifier in link.identifiers}

    async def offerable(
        self,
        provider: EnrichmentProvider,
        kind: str,
        found: Sequence[Candidate],
        *,
        whole: bool = False,
    ) -> list[Candidate]:
        """The records of `found` that may be offered, in the order found.

        A record ruled out for the item is dropped. The best few are read for the ids
        their record states, and one stating an id that contradicts the item's links
        (another IMDb id than the one it has) is dropped. With `whole`, the best few
        are read even when the item has no id yet, for comparing sources' records.
        """
        key = provider.info.key
        kept = [c for c in found if (key, c.external_id) not in self.ruled_out]
        known = self.known
        read = await with_identifiers(provider, kind, kept, known, whole=whole)
        return [c for c in read if not contradicts(c, known)]

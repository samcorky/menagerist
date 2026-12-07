"""Which sources have supplied a picture a person kept: read from the media files."""

from typing import Annotated

from fastapi import Depends

from app.modules.media.adapters.api.dependencies import get_media_repos
from app.modules.media.ports.unit_of_work import MediaRepos  # noqa: TC001


class MediaKeptPictures:
    """Answers from the media files' stored source."""

    def __init__(self, repos: MediaRepos) -> None:
        self._repos = repos

    async def providers(self) -> frozenset[str]:
        """Return the keys of the sources any kept picture came from."""
        return await self._repos.assets.source_providers()


def get_enrichment_kept_pictures(
    repos: Annotated[MediaRepos, Depends(get_media_repos)],
) -> MediaKeptPictures:
    """Provide the kept-pictures lookup for a request."""
    return MediaKeptPictures(repos)

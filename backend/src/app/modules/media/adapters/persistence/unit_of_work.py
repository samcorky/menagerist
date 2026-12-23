from typing import TYPE_CHECKING

from app.modules.media.adapters.persistence.in_memory_media_attachment_repository import (  # noqa: E501
    InMemoryMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.media_asset_repository import (
    SqlAlchemyMediaAssetRepository,
)
from app.modules.media.adapters.persistence.media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
from app.modules.media.ports.unit_of_work import MediaRepos
from app.platform.unit_of_work import SqlAlchemySessionUnitOfWork
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (  # noqa: E501
        InMemoryMediaAssetRepository,
    )
    from app.modules.media.ports.item_history import ItemHistory
    from app.modules.media.ports.unit_of_work import MediaUnitOfWork


def build_media_repos(session: AsyncSession) -> MediaRepos:
    """Build a `MediaRepos` bundle of SQLAlchemy repositories over `session`."""
    return MediaRepos(
        assets=SqlAlchemyMediaAssetRepository(session),
        attachments=SqlAlchemyMediaAttachmentRepository(session),
    )


def create_media_uow(
    session_factory: async_sessionmaker[AsyncSession],
    history: Callable[[AsyncSession], ItemHistory] | None = None,
) -> MediaUnitOfWork:
    """Wrap a session factory in a `SqlAlchemySessionUnitOfWork` for media.

    `history` builds the recorder of changes to an item's files over the session the
    change uses, so an entry commits with it; media alone keeps none.
    """
    if history is None:
        return SqlAlchemySessionUnitOfWork(session_factory, build_media_repos)

    def build(session: AsyncSession) -> MediaRepos:
        repos = build_media_repos(session)
        repos.history = history(session)
        return repos

    return SqlAlchemySessionUnitOfWork(session_factory, build)


def create_in_memory_media_uow(repos: MediaRepos) -> MediaUnitOfWork:
    """Wrap repos in an `InMemoryUnitOfWork` for tests."""
    return InMemoryUnitOfWork(repos)


def make_in_memory_repos(
    *,
    assets: InMemoryMediaAssetRepository | None = None,
    attachments: InMemoryMediaAttachmentRepository | None = None,
    history: ItemHistory | None = None,
) -> MediaRepos:
    """Build a `MediaRepos` with in-memory implementations for tests."""
    from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (  # noqa: E501
        InMemoryMediaAssetRepository,
    )

    assets = assets or InMemoryMediaAssetRepository()
    return MediaRepos(
        assets=assets,
        attachments=attachments or InMemoryMediaAttachmentRepository(assets),
        history=history,
    )

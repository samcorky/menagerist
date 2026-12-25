"""Postgres-backed `HistoryRepository`."""

from typing import TYPE_CHECKING

from sqlalchemy import and_, delete, distinct, exists, func, not_, or_, select

from app.modules.graph.adapters.persistence.models import HistoryEntryModel
from app.modules.graph.domain.history import (
    ChangeCause,
    ChangeCount,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.platform.keyset import keyset_page, timestamp_column
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    import builtins
    import uuid
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.paging import Page, PageRequest


def _to_domain(model: HistoryEntryModel) -> HistoryEntry:
    """Convert an ORM row into the domain entry."""
    return HistoryEntry(
        id=model.id,
        owner_id=model.owner_id,
        subject_kind=SubjectKind(model.subject_kind),
        subject_id=model.subject_id,
        item_ids=tuple(model.item_ids),
        kind=HistoryKind(model.kind),
        actor_id=model.actor_id,
        via_token=model.via_token,
        cause=ChangeCause(model.cause),
        run_id=model.run_id,
        changes=model.changes,
        at=model.at,
        undoes=model.undoes,
        target_id=model.target_id,
        group_id=model.group_id,
    )


class SqlAlchemyHistoryRepository:
    """Postgres-backed `HistoryRepository`, scoped to a single session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: HistoryEntry) -> None:
        """Add one entry; it is written when the transaction commits."""
        self._session.add(
            HistoryEntryModel(
                id=entry.id,
                owner_id=entry.owner_id,
                subject_kind=entry.subject_kind,
                subject_id=entry.subject_id,
                item_ids=list(entry.item_ids),
                kind=entry.kind,
                actor_id=entry.actor_id,
                via_token=entry.via_token,
                cause=entry.cause,
                run_id=entry.run_id,
                changes=entry.changes,
                at=entry.at,
                undoes=entry.undoes,
                target_id=entry.target_id,
                group_id=entry.group_id,
            )
        )

    async def get(
        self, entry_id: uuid.UUID, *, scope: ContentFilter
    ) -> HistoryEntry | None:
        """One entry in `scope`, or `None`."""
        row = await self._session.scalar(
            select(HistoryEntryModel).where(
                HistoryEntryModel.id == entry_id,
                owned_by(HistoryEntryModel, scope.user_id),
            )
        )
        return None if row is None else _to_domain(row)

    async def list_for_run(
        self, run_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` of one bulk run or one group, oldest first."""
        rows = await self._session.scalars(
            select(HistoryEntryModel)
            .where(
                or_(
                    HistoryEntryModel.run_id == run_id,
                    HistoryEntryModel.group_id == run_id,
                ),
                owned_by(HistoryEntryModel, scope.user_id),
            )
            .order_by(HistoryEntryModel.at, HistoryEntryModel.id)
        )
        return [_to_domain(row) for row in rows]

    async def has_run(self, run_id: uuid.UUID, *, scope: ContentFilter) -> bool:
        """Whether any entry in `scope` was made in the run."""
        found = await self._session.scalar(
            select(
                exists().where(
                    HistoryEntryModel.run_id == run_id,
                    owned_by(HistoryEntryModel, scope.user_id),
                )
            )
        )
        return bool(found)

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> builtins.list[HistoryEntry]:
        """Every entry in `scope` concerning the item, newest first."""
        statement = (
            select(HistoryEntryModel)
            .where(
                HistoryEntryModel.item_ids.contains([item_id]),
                owned_by(HistoryEntryModel, scope.user_id),
            )
            .order_by(HistoryEntryModel.at.desc(), HistoryEntryModel.id.desc())
        )
        rows = await self._session.scalars(statement)
        return [_to_domain(row) for row in rows]

    async def page_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter, page: PageRequest
    ) -> Page[HistoryEntry]:
        """One page of the entries concerning the item."""
        statement = select(HistoryEntryModel).where(
            HistoryEntryModel.item_ids.contains([item_id]),
            owned_by(HistoryEntryModel, scope.user_id),
        )
        return await keyset_page(
            self._session,
            statement,
            id_column=HistoryEntryModel.id,
            columns={"created_at": timestamp_column(HistoryEntryModel.at)},
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def page_for_subject(
        self,
        subject_kind: SubjectKind,
        subject_id: uuid.UUID,
        *,
        scope: ContentFilter,
        page: PageRequest,
    ) -> Page[HistoryEntry]:
        """One page of the entries about one definition."""
        statement = select(HistoryEntryModel).where(
            HistoryEntryModel.subject_kind == subject_kind.value,
            HistoryEntryModel.subject_id == subject_id,
            owned_by(HistoryEntryModel, scope.user_id),
        )
        return await keyset_page(
            self._session,
            statement,
            id_column=HistoryEntryModel.id,
            columns={"created_at": timestamp_column(HistoryEntryModel.at)},
            request=page,
            to_domain=_to_domain,
            with_total=True,
        )

    async def count_news_since(
        self, *, scope: ContentFilter, since: datetime
    ) -> builtins.list[ChangeCount]:
        """How many items changed after `since` in ways the person did not make."""
        # `is_news` in SQL: a token's change is news; so is any but their own edit,
        # which is an edit, or an enrichment or undo of one. A test holds the two
        # together.
        own_edit = and_(
            not_(HistoryEntryModel.via_token),
            or_(
                HistoryEntryModel.cause == ChangeCause.EDIT.value,
                and_(
                    HistoryEntryModel.cause.in_(
                        (ChangeCause.ENRICHMENT.value, ChangeCause.UNDO.value)
                    ),
                    HistoryEntryModel.run_id.is_(None),
                ),
            ),
        )
        rows = await self._session.execute(
            select(
                HistoryEntryModel.kind,
                HistoryEntryModel.cause,
                HistoryEntryModel.via_token,
                func.count(distinct(HistoryEntryModel.subject_id)),
            )
            .where(
                HistoryEntryModel.subject_kind == SubjectKind.ITEM.value,
                HistoryEntryModel.at > since,
                owned_by(HistoryEntryModel, scope.user_id),
                not_(own_edit),
            )
            .group_by(
                HistoryEntryModel.kind,
                HistoryEntryModel.cause,
                HistoryEntryModel.via_token,
            )
            .order_by(
                HistoryEntryModel.kind,
                HistoryEntryModel.cause,
                HistoryEntryModel.via_token,
            )
        )
        return [
            ChangeCount(
                kind=HistoryKind(kind),
                cause=ChangeCause(cause),
                via_token=via_token,
                items=items,
            )
            for kind, cause, via_token, items in rows
        ]

    async def purge_for_subject(self, subject_id: uuid.UUID) -> None:
        """Remove every entry about the definition."""
        await self._session.execute(
            delete(HistoryEntryModel).where(HistoryEntryModel.subject_id == subject_id)
        )

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Remove every entry concerning the item."""
        await self._session.execute(
            delete(HistoryEntryModel).where(
                HistoryEntryModel.item_ids.contains([item_id])
            )
        )

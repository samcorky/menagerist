"""Merge what a device remembers into the server's list, and give back the result."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, ClassVar

from app.modules.memory.domain.errors import InvalidMemoryEntryError
from app.modules.memory.domain.memory import (
    MAX_OFFERED,
    MemoryEntry,
    newest_first,
    rule_for,
)
from app.modules.memory.ports.unit_of_work import MemoryUnitOfWork
from app.shared_kernel.access import Access, OwnAccount
from app.shared_kernel.cqrs import CommandHandler

if TYPE_CHECKING:
    from app.shared_kernel.actor import Actor


@dataclass(frozen=True, kw_only=True)
class OfferedEntry:
    """What happened on a device to one key: remembered, or forgotten."""

    key: str
    value: dict[str, str]
    removed: bool


@dataclass(frozen=True, kw_only=True)
class SyncMemoryListCommand:
    """What happened on a device to a list, oldest first; none just reads it."""

    list_key: str
    entries: Sequence[OfferedEntry]


class SyncMemoryList(
    CommandHandler[MemoryUnitOfWork, SyncMemoryListCommand, list[MemoryEntry]]
):
    """Merge in what happened, stamped with the server's clock; keep the newest few.

    The last change to arrive wins, whichever device made it and whatever that
    device's clock says. Entries in one request are stamped a microsecond apart in the
    order given, so the last one named is the newest.
    """

    access: ClassVar[Access] = OwnAccount()

    async def _handle(
        self, request: SyncMemoryListCommand, actor: Actor
    ) -> list[MemoryEntry]:
        rule = rule_for(request.list_key)
        if len(request.entries) > MAX_OFFERED:
            msg = f"at most {MAX_OFFERED} entries in one sync"
            raise InvalidMemoryEntryError(rule.key, msg)
        for offered in request.entries:
            # A forgotten entry keeps no value, so only its key is checked.
            if offered.removed:
                rule.check_key(offered.key)
            else:
                rule.check(offered.key, offered.value)
        now = datetime.now(UTC)
        async with self._uow as repos:
            held = {e.key: e for e in await repos.entries.in_list(actor.id, rule.key)}
            for step, offered in enumerate(request.entries):
                at = now + timedelta(microseconds=step)
                value = {} if offered.removed else offered.value
                entry = held.get(offered.key)
                if entry is None:
                    entry = MemoryEntry.create(
                        owner_id=actor.id,
                        list_key=rule.key,
                        key=offered.key,
                        value=value,
                        at=at,
                        removed=offered.removed,
                    )
                    held[offered.key] = entry
                else:
                    entry.offer(value, at, removed=offered.removed)
                await repos.entries.save(entry)
            ordered = newest_first(list(held.values()))
            kept, dropped = ordered[: rule.limit], ordered[rule.limit :]
            if dropped:
                await repos.entries.delete(actor.id, rule.key, [e.key for e in dropped])
            await self._uow.commit()
        return kept

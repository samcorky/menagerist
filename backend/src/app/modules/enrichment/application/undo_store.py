"""Keeping what is needed to undo an apply, for a short while, on the server.

The browser is given only a token. The values to put back stay here, so a client
can never ask for a value that was not the item's, and they expire by themselves.
"""

import secrets
from datetime import timedelta
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.domain.undo import UndoRecord
from app.shared_kernel.short_lived_store import ShortLivedStoreError

if TYPE_CHECKING:
    from app.shared_kernel.short_lived_store import ShortLivedStore

UNDO_NAMESPACE: Final = "enrichment_undo"
UNDO_WINDOW: Final = timedelta(hours=1)

logger = structlog.get_logger()


async def keep(store: ShortLivedStore, record: UndoRecord) -> str | None:
    """Keep `record` for the undo window and return its token, or `None`.

    Undo is a convenience, so a store that is down, or a record too large for it,
    only means there is nothing to undo with: the apply that made it has succeeded.
    """
    token = secrets.token_urlsafe(18)
    try:
        await store.put(UNDO_NAMESPACE, token, record.to_json(), ttl=UNDO_WINDOW)
    except ShortLivedStoreError, ValueError:
        logger.warning("undo record could not be kept")
        return None
    return token


async def recall(store: ShortLivedStore, token: str) -> UndoRecord | None:
    """Return the record for `token`, or `None` if there is none that can be read."""
    try:
        stored = await store.get(UNDO_NAMESPACE, token)
    except ShortLivedStoreError, ValueError:
        return None
    if not isinstance(stored, dict):
        return None
    try:
        return UndoRecord.from_json(stored)
    except KeyError, TypeError, ValueError:
        return None


async def forget(store: ShortLivedStore, token: str) -> None:
    """Forget the record so it cannot be used again; a store that is down expires it."""
    try:
        await store.delete(UNDO_NAMESPACE, token)
    except ShortLivedStoreError:
        logger.warning("undo record could not be removed")

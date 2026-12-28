"""Asking several sources at once."""

import asyncio
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Coroutine, Iterable


async def side_by_side[T](calls: Iterable[Coroutine[Any, Any, T]]) -> list[T]:
    """Run the calls together and return their results in the order given.

    Each call turns a busy, down or missing source into a value, so only a bug raises.
    A bug cancels the calls still running, rather than leaving them to use their
    sources' allowance after the request has already failed, and is raised as itself.
    """
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(call) for call in calls]
    except ExceptionGroup as failed:
        # Callers sort errors by type, as they did with `gather`, so the first failure
        # is raised as itself; the whole group stays in its traceback for the log.
        first: BaseException = failed
        while isinstance(first, BaseExceptionGroup):
            first = first.exceptions[0]
        raise first from failed
    return [task.result() for task in tasks]

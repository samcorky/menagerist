"""Asking several sources at once."""

import asyncio

import pytest

from app.modules.enrichment.application.side_by_side import side_by_side


async def test_the_answers_come_back_in_the_order_asked() -> None:
    """Whichever source answers first."""

    async def answer(value: int, delay: float) -> int:
        await asyncio.sleep(delay)
        return value

    assert await side_by_side([answer(1, 0.02), answer(2, 0), answer(3, 0.01)]) == [
        1,
        2,
        3,
    ]


async def test_a_bug_in_one_call_cancels_the_others() -> None:
    """They no longer go on asking their sources after the request has failed."""
    finished: list[str] = []
    cancelled: list[str] = []

    async def slow() -> str:
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.append("slow")
            raise
        finished.append("slow")
        return "slow"

    async def broken() -> str:
        await asyncio.sleep(0)
        raise KeyError("bug")

    with pytest.raises(ExceptionGroup) as raised:
        await side_by_side([slow(), broken()])

    assert raised.group_contains(KeyError)
    assert (cancelled, finished) == (["slow"], [])

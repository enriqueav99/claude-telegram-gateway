import asyncio

import pytest

from handlers import claude as ch
from modules import chat_queue


@pytest.fixture(autouse=True)
def _reset_states(monkeypatch) -> None:
    monkeypatch.setattr(chat_queue, "_states", {})


async def test_cancel_in_flight_cancels_chat_and_bg_tasks() -> None:
    async def _sleep_forever():
        await asyncio.sleep(10)

    state = chat_queue.get("chat1")
    chat_task = asyncio.create_task(_sleep_forever())
    state.current_task = chat_task

    bg_task = asyncio.create_task(_sleep_forever())
    bot_data = {"bg_tasks": {"chat1": [bg_task]}}

    await ch.cancel_in_flight(bot_data)

    assert chat_task.cancelled()
    assert bg_task.cancelled()


async def test_cancel_in_flight_ignores_already_done_tasks() -> None:
    async def _noop():
        return "done"

    task = asyncio.create_task(_noop())
    await task  # already finished

    bot_data = {"bg_tasks": {"chat1": [task]}}
    # Must not raise even though the task is already done.
    await ch.cancel_in_flight(bot_data)
    assert task.result() == "done"


async def test_cancel_in_flight_noop_when_nothing_running() -> None:
    await ch.cancel_in_flight({"bg_tasks": {}})

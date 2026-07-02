import asyncio

import pytest

from modules import chat_queue


@pytest.fixture(autouse=True)
def _reset_states(monkeypatch) -> None:
    monkeypatch.setattr(chat_queue, "_states", {})


def test_get_creates_and_reuses_state() -> None:
    s1 = chat_queue.get("chat1")
    s2 = chat_queue.get("chat1")
    assert s1 is s2
    assert chat_queue.get("chat2") is not s1


async def test_is_busy_reflects_lock() -> None:
    state = chat_queue.get("chat1")
    assert state.is_busy() is False
    async with state.lock:
        assert state.is_busy() is True
    assert state.is_busy() is False


async def test_abort_cancels_current_task() -> None:
    state = chat_queue.get("chat1")

    async def _work():
        await asyncio.sleep(10)

    task = asyncio.create_task(_work())
    state.current_task = task
    assert await state.abort() is True
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_abort_returns_false_when_nothing_running() -> None:
    state = chat_queue.get("chat1")
    assert await state.abort() is False


def test_all_states_lists_everything() -> None:
    chat_queue.get("chat1")
    chat_queue.get("chat2")
    assert len(chat_queue.all_states()) == 2

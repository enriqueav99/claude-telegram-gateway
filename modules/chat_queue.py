"""Per-chat serialization lock and abort support."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ChatState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    current_task: Optional[asyncio.Task] = None

    def is_busy(self) -> bool:
        return self.lock.locked()

    async def abort(self) -> bool:
        if self.current_task and not self.current_task.done():
            self.current_task.cancel()
            return True
        return False


_states: dict[str, ChatState] = {}


def get(chat_id: str) -> ChatState:
    if chat_id not in _states:
        _states[chat_id] = ChatState()
    return _states[chat_id]


def all_states() -> list[ChatState]:
    return list(_states.values())

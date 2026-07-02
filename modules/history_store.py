"""Historial de mensajes por sesión para /find."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from modules.jsonstore import atomic_write_json

HISTORY_FILE = Path("data/history.json")
MAX_ENTRIES_PER_USER = 500
MAX_RESULTS = 5


@dataclass
class HistoryEntry:
    session: str
    ts: str
    q: str
    a: str


class HistoryStore:
    def __init__(self) -> None:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, list] = self._load()

    def _load(self) -> dict:
        if HISTORY_FILE.exists():
            try:
                return json.loads(HISTORY_FILE.read_text())
            except Exception:
                return {}
        return {}

    def _save(self) -> None:
        atomic_write_json(HISTORY_FILE, self._data)

    def add(self, chat_id: str, session: str, q: str, a: str) -> None:
        entries = self._data.setdefault(chat_id, [])
        entries.append(
            {
                "session": session,
                "ts": datetime.now(timezone.utc).isoformat(),
                "q": q[:300],
                "a": a[:500],
            }
        )
        if len(entries) > MAX_ENTRIES_PER_USER:
            self._data[chat_id] = entries[-MAX_ENTRIES_PER_USER:]
        self._save()

    def search(self, chat_id: str, query: str) -> list[HistoryEntry]:
        q_lower = query.lower()
        results = []
        for entry in reversed(self._data.get(chat_id, [])):
            if q_lower in entry["q"].lower() or q_lower in entry["a"].lower():
                results.append(HistoryEntry(**entry))
            if len(results) >= MAX_RESULTS:
                break
        return results

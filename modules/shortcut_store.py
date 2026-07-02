"""Persistencia de atajos de prompts por chat."""

from __future__ import annotations

import json
from pathlib import Path

from modules.jsonstore import atomic_write_json

SHORTCUTS_FILE = Path("data/shortcuts.json")


def _load() -> dict:
    if SHORTCUTS_FILE.exists():
        try:
            return json.loads(SHORTCUTS_FILE.read_text())
        except Exception:
            return {}
    return {}


def _save(data: dict) -> None:
    atomic_write_json(SHORTCUTS_FILE, data)


def list_shortcuts(chat_id: str) -> dict[str, str]:
    return _load().get(chat_id, {})


def get(chat_id: str, name: str) -> str | None:
    return _load().get(chat_id, {}).get(name)


def add(chat_id: str, name: str, prompt: str) -> None:
    data = _load()
    data.setdefault(chat_id, {})[name] = prompt
    _save(data)


def delete(chat_id: str, name: str) -> bool:
    data = _load()
    if name not in data.get(chat_id, {}):
        return False
    del data[chat_id][name]
    _save(data)
    return True

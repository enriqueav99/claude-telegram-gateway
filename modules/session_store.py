"""Persistencia de sesiones de Claude por chat de Telegram."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from modules.jsonstore import atomic_write_json

SESSIONS_FILE = Path("data/sessions.json")


@dataclass
class Session:
    name: str
    claude_session_id: str
    created_at: str
    last_used_at: str
    total_cost_usd: float = 0.0
    model: str = ""
    system_prompt: str = ""
    cwd: str = ""
    safe: bool = False


class SessionStore:
    def __init__(self) -> None:
        SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, dict] = self._load()

    def _load(self) -> dict:
        if SESSIONS_FILE.exists():
            try:
                return json.loads(SESSIONS_FILE.read_text())
            except Exception:
                return {}
        return {}

    def _save(self) -> None:
        atomic_write_json(SESSIONS_FILE, self._data)

    def _user(self, chat_id: str) -> dict:
        if chat_id not in self._data:
            self._data[chat_id] = {"active": None, "sessions": {}}
        return self._data[chat_id]

    def active_session(self, chat_id: str) -> Session | None:
        user = self._user(chat_id)
        name = user["active"]
        if not name or name not in user["sessions"]:
            return None
        return self._to_session(user["sessions"][name])

    def get(self, chat_id: str, name: str) -> Session | None:
        sessions = self._user(chat_id)["sessions"]
        if name not in sessions:
            return None
        return self._to_session(sessions[name])

    def list(self, chat_id: str) -> list[Session]:
        return [self._to_session(s) for s in self._user(chat_id)["sessions"].values()]

    def create(self, chat_id: str, name: str) -> Session:
        now = datetime.now(timezone.utc).isoformat()
        session = Session(
            name=name, claude_session_id="", created_at=now, last_used_at=now
        )
        user = self._user(chat_id)
        user["sessions"][name] = asdict(session)
        user["active"] = name
        self._save()
        return session

    def update_claude_id(self, chat_id: str, name: str, claude_session_id: str) -> None:
        user = self._user(chat_id)
        if name in user["sessions"]:
            user["sessions"][name]["claude_session_id"] = claude_session_id
            user["sessions"][name]["last_used_at"] = datetime.now(
                timezone.utc
            ).isoformat()
            self._save()

    def add_cost(self, chat_id: str, name: str, amount: float) -> None:
        user = self._user(chat_id)
        if name in user["sessions"] and amount:
            user["sessions"][name]["total_cost_usd"] = (
                user["sessions"][name].get("total_cost_usd", 0.0) + amount
            )
            self._save()

    def set_field(self, chat_id: str, name: str, **kwargs: str) -> bool:
        user = self._user(chat_id)
        if name not in user["sessions"]:
            return False
        user["sessions"][name].update(kwargs)
        self._save()
        return True

    def total_cost(self, chat_id: str) -> float:
        return sum(s.total_cost_usd for s in self.list(chat_id))

    def add_daily_cost(self, chat_id: str, amount: float) -> float:
        user = self._user(chat_id)
        today = datetime.now(timezone.utc).date().isoformat()
        if user.get("daily_cost_date") != today:
            user["daily_cost_date"] = today
            user["daily_cost_usd"] = 0.0
        user["daily_cost_usd"] = round(user.get("daily_cost_usd", 0.0) + amount, 6)
        self._save()
        return user["daily_cost_usd"]

    def get_daily_cost(self, chat_id: str) -> float:
        user = self._user(chat_id)
        today = datetime.now(timezone.utc).date().isoformat()
        if user.get("daily_cost_date") != today:
            return 0.0
        return user.get("daily_cost_usd", 0.0)

    def switch(self, chat_id: str, name: str) -> bool:
        user = self._user(chat_id)
        if name not in user["sessions"]:
            return False
        user["active"] = name
        self._save()
        return True

    def delete(self, chat_id: str, name: str) -> bool:
        user = self._user(chat_id)
        if name not in user["sessions"]:
            return False
        del user["sessions"][name]
        if user["active"] == name:
            remaining = list(user["sessions"].keys())
            user["active"] = remaining[-1] if remaining else None
        self._save()
        return True

    def _to_session(self, data: dict) -> Session:
        return Session(
            name=data["name"],
            claude_session_id=data["claude_session_id"],
            created_at=data["created_at"],
            last_used_at=data["last_used_at"],
            total_cost_usd=data.get("total_cost_usd", 0.0),
            model=data.get("model", ""),
            system_prompt=data.get("system_prompt", ""),
            cwd=data.get("cwd", ""),
            safe=data.get("safe", False),
        )

"""Read/write MCP server entries in ~/.claude/settings.json."""

from __future__ import annotations

import json
from pathlib import Path

from modules.jsonstore import atomic_write_json

SETTINGS_FILE = Path.home() / ".claude" / "settings.json"


class SettingsError(Exception):
    """settings.json existe pero no se puede parsear; abortar antes de machacarlo."""


def _load() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text())
        except Exception as exc:
            raise SettingsError(
                f"No se pudo leer {SETTINGS_FILE}: {exc}. "
                "Arréglalo a mano antes de modificar MCPs."
            ) from exc
    return {}


def _save(data: dict) -> None:
    atomic_write_json(SETTINGS_FILE, data)


def list_servers() -> dict[str, dict]:
    return _load().get("mcpServers", {})


def add_server(
    name: str, command: str, args: list[str] | None = None, env: dict | None = None
) -> None:
    data = _load()
    data.setdefault("mcpServers", {})[name] = {
        "command": command,
        "args": args or [],
        **({"env": env} if env else {}),
    }
    _save(data)


def delete_server(name: str) -> bool:
    data = _load()
    servers = data.get("mcpServers", {})
    if name not in servers:
        return False
    del servers[name]
    data["mcpServers"] = servers
    _save(data)
    return True

"""Fetches available Claude models from the Anthropic API."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import aiohttp

log = logging.getLogger(__name__)

_API_URL = "https://api.anthropic.com/v1/models"
_ANTHROPIC_VERSION = "2023-06-01"
_CREDENTIALS_FILE = Path.home() / ".claude" / ".credentials.json"


def _auth_headers() -> dict[str, str]:
    """Return auth headers using the Claude Code OAuth token."""
    creds = json.loads(_CREDENTIALS_FILE.read_text())
    oauth = creds["claudeAiOauth"]
    expires_at = oauth.get("expiresAt") or 0
    if expires_at > 1e12:  # milisegundos → segundos
        expires_at /= 1000
    if expires_at and expires_at < time.time():
        raise RuntimeError(
            "El token OAuth de Claude Code ha expirado. "
            "Se renovará solo al usar el CLI; reintenta en un momento."
        )
    token = oauth["accessToken"]
    return {
        "Authorization": f"Bearer {token}",
        "anthropic-version": _ANTHROPIC_VERSION,
    }


@dataclass
class ModelInfo:
    id: str
    display_name: str


async def fetch_models() -> list[ModelInfo]:
    headers = _auth_headers()
    models = []
    after_id: str | None = None

    async with aiohttp.ClientSession() as session:
        while True:
            params: dict[str, str | int] = {"limit": 100}
            if after_id:
                params["after_id"] = after_id

            async with session.get(
                _API_URL,
                headers=headers,
                params=params,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()

            for item in data.get("data", []):
                models.append(ModelInfo(
                    id=item.get("id", ""),
                    display_name=item.get("display_name", item.get("id", "")),
                ))

            if not data.get("has_more"):
                break
            after_id = data.get("last_id")
            if not after_id:
                break

    return models

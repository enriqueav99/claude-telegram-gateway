"""Persistencia de prompts programados (cron) por chat."""

from __future__ import annotations

import json
from pathlib import Path

from modules.jsonstore import atomic_write_json

CRON_FILE = Path("data/cron_prompts.json")


def _load() -> dict:
    if CRON_FILE.exists():
        try:
            return json.loads(CRON_FILE.read_text())
        except Exception:
            return {"next_id": 1, "jobs": []}
    return {"next_id": 1, "jobs": []}


def _save(data: dict) -> None:
    atomic_write_json(CRON_FILE, data)


def list_jobs(chat_id: str | None = None) -> list[dict]:
    jobs = _load()["jobs"]
    if chat_id is None:
        return jobs
    return [j for j in jobs if j["chat_id"] == chat_id]


def add(chat_id: str, time_str: str, prompt: str) -> dict:
    data = _load()
    job = {
        "id": data["next_id"],
        "chat_id": chat_id,
        "time": time_str,
        "prompt": prompt,
    }
    data["jobs"].append(job)
    data["next_id"] += 1
    _save(data)
    return job


def delete(chat_id: str, job_id: int) -> bool:
    data = _load()
    before = len(data["jobs"])
    data["jobs"] = [
        j for j in data["jobs"] if not (j["id"] == job_id and j["chat_id"] == chat_id)
    ]
    if len(data["jobs"]) == before:
        return False
    _save(data)
    return True

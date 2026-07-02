"""Write bot status to data/status.json for external monitoring."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

LOCAL_STATUS_FILE = Path("data/status.json")
_shared_path = os.getenv("SHARED_STATUS_FILE", "")
SHARED_STATUS_FILE = Path(_shared_path) if _shared_path else None


def write(session_count: int, active_sessions: int) -> None:
    payload = json.dumps(
        {
            "alive": True,
            "pid": os.getpid(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "session_count": session_count,
            "active_sessions": active_sessions,
        },
        indent=2,
    )

    LOCAL_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_STATUS_FILE.write_text(payload)

    if SHARED_STATUS_FILE is not None:
        try:
            SHARED_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
            SHARED_STATUS_FILE.write_text(payload)
        except Exception:
            pass


def read(path: Path | None = None) -> dict | None:
    target = path or LOCAL_STATUS_FILE
    try:
        data = json.loads(target.read_text())
        updated = datetime.fromisoformat(data["updated_at"])
        age_s = (datetime.now(timezone.utc) - updated).total_seconds()
        data["age_seconds"] = int(age_s)
        data["stale"] = age_s > 120
        return data
    except Exception:
        return None

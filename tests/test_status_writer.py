import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from modules import status_writer


def test_write_creates_local_status_file(tmp_path: Path, monkeypatch) -> None:
    local = tmp_path / "data" / "status.json"
    monkeypatch.setattr(status_writer, "LOCAL_STATUS_FILE", local)
    monkeypatch.setattr(status_writer, "SHARED_STATUS_FILE", None)

    status_writer.write(session_count=3, active_sessions=1)

    data = json.loads(local.read_text())
    assert data["alive"] is True
    assert data["session_count"] == 3


def test_write_mirrors_to_shared_path_when_set(tmp_path: Path, monkeypatch) -> None:
    local = tmp_path / "data" / "status.json"
    shared = tmp_path / "shared" / "status.json"
    monkeypatch.setattr(status_writer, "LOCAL_STATUS_FILE", local)
    monkeypatch.setattr(status_writer, "SHARED_STATUS_FILE", shared)

    status_writer.write(session_count=1, active_sessions=1)

    assert json.loads(shared.read_text())["session_count"] == 1


def test_no_shared_write_when_unset(tmp_path: Path, monkeypatch) -> None:
    local = tmp_path / "data" / "status.json"
    monkeypatch.setattr(status_writer, "LOCAL_STATUS_FILE", local)
    monkeypatch.setattr(status_writer, "SHARED_STATUS_FILE", None)

    # Must not raise even though there's nowhere else configured to write.
    status_writer.write(session_count=0, active_sessions=0)
    assert local.exists()


def test_read_reports_stale_after_age(tmp_path: Path) -> None:
    local = tmp_path / "status.json"
    old_ts = (datetime.now(timezone.utc) - timedelta(seconds=200)).isoformat()
    local.write_text(json.dumps({"alive": True, "updated_at": old_ts}))
    data = status_writer.read(local)
    assert data["stale"] is True


def test_read_missing_file_returns_none(tmp_path: Path) -> None:
    assert status_writer.read(tmp_path / "missing.json") is None

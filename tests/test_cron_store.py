from pathlib import Path

import pytest

from modules import cron_store


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cron_store, "CRON_FILE", tmp_path / "cron.json")


def test_add_list_delete() -> None:
    job = cron_store.add("chat1", "08:00", "buenos dias")
    assert job["id"] == 1
    assert cron_store.list_jobs("chat1") == [job]
    assert cron_store.list_jobs("chat2") == []

    job2 = cron_store.add("chat1", "09:00", "otro")
    assert job2["id"] == 2

    assert cron_store.delete("chat1", job["id"]) is True
    assert cron_store.delete("chat1", job["id"]) is False
    assert [j["id"] for j in cron_store.list_jobs("chat1")] == [2]


def test_delete_wrong_chat_id_fails() -> None:
    job = cron_store.add("chat1", "08:00", "x")
    assert cron_store.delete("chat2", job["id"]) is False


def test_list_jobs_without_chat_id_returns_all() -> None:
    cron_store.add("chat1", "08:00", "a")
    cron_store.add("chat2", "09:00", "b")
    assert len(cron_store.list_jobs()) == 2


def test_corrupt_file_falls_back_to_empty(tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "cron.json"
    f.write_text("{not valid json")
    monkeypatch.setattr(cron_store, "CRON_FILE", f)
    assert cron_store.list_jobs() == []

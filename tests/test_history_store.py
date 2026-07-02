from pathlib import Path

import pytest

import modules.history_store as hs
from modules.history_store import HistoryStore


@pytest.fixture
def store(tmp_path: Path, monkeypatch) -> HistoryStore:
    monkeypatch.setattr(hs, "HISTORY_FILE", tmp_path / "history.json")
    return HistoryStore()


def test_add_and_search(store: HistoryStore) -> None:
    store.add("chat1", "work", "cual es el uso de disco", "el disco esta al 80%")
    results = store.search("chat1", "disco")
    assert len(results) == 1
    assert results[0].session == "work"


def test_search_is_case_insensitive(store: HistoryStore) -> None:
    store.add("chat1", "work", "primero", "respuesta 1")
    store.add("chat1", "work", "SEGUNDO", "respuesta 2")
    results = store.search("chat1", "segundo")
    assert len(results) == 1
    assert "SEGUNDO" in results[0].q


def test_search_most_recent_first(store: HistoryStore) -> None:
    store.add("chat1", "work", "disco lleno", "a1")
    store.add("chat1", "work", "disco vacio", "a2")
    results = store.search("chat1", "disco")
    assert results[0].q == "disco vacio"
    assert results[1].q == "disco lleno"


def test_caps_entries_per_user(store: HistoryStore) -> None:
    for i in range(hs.MAX_ENTRIES_PER_USER + 10):
        store.add("chat1", "work", f"q{i}", f"a{i}")
    assert len(store._data["chat1"]) == hs.MAX_ENTRIES_PER_USER
    # oldest entries are the ones dropped
    assert store._data["chat1"][0]["q"] == "q10"

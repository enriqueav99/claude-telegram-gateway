from pathlib import Path

import pytest

from modules import session_store as ss


@pytest.fixture
def store(tmp_path: Path, monkeypatch) -> ss.SessionStore:
    monkeypatch.setattr(ss, "SESSIONS_FILE", tmp_path / "sessions.json")
    return ss.SessionStore()


def test_create_and_get(store: ss.SessionStore) -> None:
    s = store.create("chat1", "work")
    assert s.name == "work"
    assert store.active_session("chat1").name == "work"
    assert store.get("chat1", "work") is not None
    assert store.get("chat1", "missing") is None


def test_persists_across_instances(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ss, "SESSIONS_FILE", tmp_path / "sessions.json")
    ss.SessionStore().create("chat1", "work")
    reloaded = ss.SessionStore()
    assert reloaded.get("chat1", "work") is not None


def test_set_field_and_cost(store: ss.SessionStore) -> None:
    store.create("chat1", "work")
    store.set_field("chat1", "work", model="claude-opus-4-8", safe=True)
    s = store.get("chat1", "work")
    assert s.model == "claude-opus-4-8"
    assert s.safe is True

    store.add_cost("chat1", "work", 0.5)
    store.add_cost("chat1", "work", 0.25)
    assert store.total_cost("chat1") == pytest.approx(0.75)


def test_set_field_on_unknown_session_returns_false(store: ss.SessionStore) -> None:
    assert store.set_field("chat1", "nope", model="x") is False


def test_switch_and_delete(store: ss.SessionStore) -> None:
    store.create("chat1", "a")
    store.create("chat1", "b")
    assert store.switch("chat1", "a") is True
    assert store.active_session("chat1").name == "a"

    assert store.delete("chat1", "a") is True
    # active session falls back to a remaining one
    assert store.active_session("chat1").name == "b"


def test_delete_last_session_leaves_no_active(store: ss.SessionStore) -> None:
    store.create("chat1", "only")
    assert store.delete("chat1", "only") is True
    assert store.active_session("chat1") is None


def test_delete_unknown_returns_false(store: ss.SessionStore) -> None:
    assert store.delete("chat1", "nope") is False


def test_switch_unknown_returns_false(store: ss.SessionStore) -> None:
    assert store.switch("chat1", "nope") is False


def test_daily_cost_accumulates(store: ss.SessionStore) -> None:
    store.create("chat1", "work")
    assert store.get_daily_cost("chat1") == 0.0
    total = store.add_daily_cost("chat1", 1.5)
    assert total == 1.5
    total = store.add_daily_cost("chat1", 0.5)
    assert total == 2.0
    assert store.get_daily_cost("chat1") == 2.0

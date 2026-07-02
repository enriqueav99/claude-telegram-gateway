from pathlib import Path

import pytest

from modules import shortcut_store


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(shortcut_store, "SHORTCUTS_FILE", tmp_path / "shortcuts.json")


def test_add_get_list_delete() -> None:
    shortcut_store.add("chat1", "logs", "revisa logs de docker")
    assert shortcut_store.get("chat1", "logs") == "revisa logs de docker"
    assert shortcut_store.list_shortcuts("chat1") == {"logs": "revisa logs de docker"}
    assert shortcut_store.get("chat1", "missing") is None

    assert shortcut_store.delete("chat1", "logs") is True
    assert shortcut_store.delete("chat1", "logs") is False
    assert shortcut_store.list_shortcuts("chat1") == {}


def test_shortcuts_are_isolated_per_chat() -> None:
    shortcut_store.add("chat1", "x", "prompt uno")
    shortcut_store.add("chat2", "x", "prompt dos")
    assert shortcut_store.get("chat1", "x") == "prompt uno"
    assert shortcut_store.get("chat2", "x") == "prompt dos"

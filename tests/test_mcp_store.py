import json
from pathlib import Path

import pytest

from modules import mcp_store


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mcp_store, "SETTINGS_FILE", tmp_path / "settings.json")


def test_add_list_delete() -> None:
    mcp_store.add_server("myserver", "npx", ["-y", "some-mcp"])
    servers = mcp_store.list_servers()
    assert servers["myserver"]["command"] == "npx"
    assert servers["myserver"]["args"] == ["-y", "some-mcp"]

    assert mcp_store.delete_server("myserver") is True
    assert mcp_store.delete_server("myserver") is False
    assert mcp_store.list_servers() == {}


def test_preserves_unrelated_settings_keys() -> None:
    mcp_store.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    mcp_store.SETTINGS_FILE.write_text('{"otherKey": "keep-me"}')

    mcp_store.add_server("s1", "cmd")

    data = json.loads(mcp_store.SETTINGS_FILE.read_text())
    assert data["otherKey"] == "keep-me"
    assert "s1" in data["mcpServers"]


def test_raises_settings_error_on_corrupt_json() -> None:
    mcp_store.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    mcp_store.SETTINGS_FILE.write_text("{not valid json")
    with pytest.raises(mcp_store.SettingsError):
        mcp_store.list_servers()

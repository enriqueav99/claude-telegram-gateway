import json
from pathlib import Path

import pytest

from modules.jsonstore import atomic_write_json


def test_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "data.json"
    atomic_write_json(target, {"a": 1, "b": [1, 2, 3]})
    assert json.loads(target.read_text()) == {"a": 1, "b": [1, 2, 3]}


def test_no_leftover_temp_files_on_success(tmp_path: Path) -> None:
    target = tmp_path / "data.json"
    atomic_write_json(target, {"x": 1})
    leftovers = [f.name for f in tmp_path.iterdir() if f.name.startswith(".data_")]
    assert leftovers == []


def test_original_file_untouched_if_write_fails(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "data.json"
    atomic_write_json(target, {"first": True})

    def _boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr("os.fsync", _boom)
    with pytest.raises(OSError):
        atomic_write_json(target, {"second": True})

    assert json.loads(target.read_text()) == {"first": True}
    leftovers = [f.name for f in tmp_path.iterdir() if f.name.startswith(".data_")]
    assert leftovers == []

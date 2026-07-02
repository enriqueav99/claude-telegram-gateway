import json
import os
import stat
from pathlib import Path

import pytest

from modules import claude_runner

FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys

argv_log = os.environ.get("FAKE_CLAUDE_ARGV_LOG")
if argv_log:
    with open(argv_log, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")

mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
if mode == "not_found":
    print(json.dumps({
        "type": "result", "result": "", "session_id": "",
        "errors": ["No conversation found"],
    }))
else:
    print(json.dumps({
        "type": "assistant",
        "message": {"content": [{"type": "text", "text": "hola"}]},
    }))
    print(json.dumps({
        "type": "result", "result": "hola mundo", "session_id": "sess-abc",
        "total_cost_usd": 0.02, "is_error": False,
    }))
"""


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "claude"
    script.write_text(FAKE_CLAUDE)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)

    argv_log = tmp_path / "argv.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_ARGV_LOG", str(argv_log))
    return argv_log


def _argv_lines(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text().splitlines()]


async def test_safe_mode_omits_dangerous_flag(fake_claude: Path) -> None:
    result = await claude_runner.run(message="hola", model="claude-opus-4-8", safe=True)
    assert result.text == "hola mundo"
    assert result.cost_usd == pytest.approx(0.02)
    assert result.error is False

    argv = _argv_lines(fake_claude)[0]
    assert "--dangerously-skip-permissions" not in argv
    assert argv[argv.index("--model") + 1] == "claude-opus-4-8"


async def test_unsafe_mode_includes_dangerous_flag(fake_claude: Path) -> None:
    await claude_runner.run(message="hola", model="claude-sonnet-5", safe=False)
    argv = _argv_lines(fake_claude)[0]
    assert "--dangerously-skip-permissions" in argv


async def test_model_id_passed_through_raw(fake_claude: Path) -> None:
    # Regression test: MODEL_ALIASES was removed, model strings must reach
    # the CLI untouched so new model IDs never need a code change.
    await claude_runner.run(message="hola", model="some-future-model-id")
    argv = _argv_lines(fake_claude)[0]
    assert argv[argv.index("--model") + 1] == "some-future-model-id"


async def test_no_model_means_no_model_flag(fake_claude: Path) -> None:
    await claude_runner.run(message="hola")
    argv = _argv_lines(fake_claude)[0]
    assert "--model" not in argv


async def test_claude_not_found_on_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))  # empty dir, no `claude` binary
    result = await claude_runner.run(message="hola")
    assert result.error is True
    assert "no encontrado" in result.text


async def test_session_not_found_retries_without_resume(
    fake_claude: Path, monkeypatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "not_found")
    await claude_runner.run(message="hola", session_id="old-session")

    lines = _argv_lines(fake_claude)
    assert len(lines) == 2
    assert "--resume" in lines[0] and "old-session" in lines[0]
    assert "--resume" not in lines[1]


def test_describe_tool_uses_first_matching_field() -> None:
    desc = claude_runner.describe_tool("Bash", {"command": "ls -la\nsecond line"})
    assert desc == "💻 Bash: ls -la"


def test_describe_tool_truncates_long_detail() -> None:
    desc = claude_runner.describe_tool("Read", {"file_path": "x" * 200})
    assert len(desc) <= len("📖 Read: ") + 80


def test_describe_tool_falls_back_to_no_detail() -> None:
    desc = claude_runner.describe_tool("TodoWrite", {"todos": []})
    assert desc == "📋 TodoWrite"


def test_describe_tool_unknown_tool_uses_default_icon() -> None:
    desc = claude_runner.describe_tool("SomeNewTool", {"query": "q"})
    assert desc == "⚙️ SomeNewTool: q"

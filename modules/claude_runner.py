"""Wrapper sobre el CLI de Claude Code para llamadas headless."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

TIMEOUT = 1200
# El CLI emite líneas JSON enormes (tool results); el límite por defecto
# de asyncio (64KB) rompe el stream con LimitOverrunError
STREAM_LIMIT = 10 * 1024 * 1024


@dataclass
class ClaudeResult:
    text: str
    session_id: str
    cost_usd: float = 0.0
    error: bool = False
    session_not_found: bool = False


_TOOL_ICONS = {
    "Bash": "💻",
    "Read": "📖",
    "Edit": "✏️",
    "Write": "📝",
    "Grep": "🔍",
    "Glob": "🔍",
    "WebSearch": "🌐",
    "WebFetch": "🌐",
    "Agent": "🤖",
    "TodoWrite": "📋",
}


def describe_tool(name: str, tool_input: dict) -> str:
    icon = _TOOL_ICONS.get(name, "⚙️")
    detail = (
        tool_input.get("command")
        or tool_input.get("file_path")
        or tool_input.get("pattern")
        or tool_input.get("query")
        or tool_input.get("url")
        or tool_input.get("description")
        or ""
    )
    detail = str(detail).split("\n")[0][:80]
    return f"{icon} {name}: {detail}" if detail else f"{icon} {name}"


async def run(
    message: str,
    session_id: str | None = None,
    on_text: Callable[[str], Awaitable[None]] | None = None,
    model: str | None = None,
    system_prompt: str | None = None,
    cwd: str | None = None,
    on_tool: Callable[[str], Awaitable[None]] | None = None,
    safe: bool = False,
) -> ClaudeResult:
    result = await _call(
        message, session_id, on_text, model, system_prompt, cwd, on_tool, safe
    )
    if result.session_not_found and session_id:
        log.warning("Sesión %s no encontrada, iniciando nueva", session_id)
        result = await _call(
            message, None, on_text, model, system_prompt, cwd, on_tool, safe
        )
    return result


async def _call(
    message: str,
    session_id: str | None,
    on_text: Callable[[str], Awaitable[None]] | None = None,
    model: str | None = None,
    system_prompt: str | None = None,
    cwd: str | None = None,
    on_tool: Callable[[str], Awaitable[None]] | None = None,
    safe: bool = False,
) -> ClaudeResult:
    cmd = [
        "claude",
        "-p",
        message,
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    if not safe:
        cmd.append("--dangerously-skip-permissions")
    if on_text:
        cmd.append("--include-partial-messages")
    if session_id:
        cmd += ["--resume", session_id]
    if model:
        cmd += ["--model", model]
    if system_prompt:
        cmd += ["--system-prompt", system_prompt]

    home = Path.home()
    env = {**os.environ, "HOME": str(home)}
    workdir = Path(cwd) if cwd else home
    if not workdir.is_dir():
        log.warning("cwd %s no existe, usando home", workdir)
        workdir = home

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=workdir,
            limit=STREAM_LIMIT,
        )
    except FileNotFoundError:
        return ClaudeResult(
            text="❌ `claude` CLI no encontrado en PATH.",
            session_id=session_id or "",
            error=True,
        )

    stderr_chunks: list[bytes] = []

    async def _drain_stderr() -> None:
        # Consumir stderr en paralelo evita deadlock si el CLI llena el pipe
        async for raw in proc.stderr:
            if sum(len(c) for c in stderr_chunks) < 64_000:
                stderr_chunks.append(raw)

    stderr_task = asyncio.create_task(_drain_stderr())

    async def _kill_proc() -> None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()

    async def _read() -> ClaudeResult:
        accumulated_text = ""
        async for raw in proc.stdout:
            line = raw.decode(errors="replace").strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue

            etype = event.get("type")

            if etype == "assistant":
                for block in event.get("message", {}).get("content", []):
                    btype = block.get("type")
                    if btype == "text" and block.get("text") and on_text:
                        accumulated_text = block["text"]
                        await on_text(accumulated_text)
                    elif btype == "tool_use" and on_tool:
                        await on_tool(
                            describe_tool(
                                block.get("name", "?"), block.get("input") or {}
                            )
                        )

            elif etype == "result":
                errors = event.get("errors") or []
                if any("No conversation found" in e for e in errors):
                    return ClaudeResult(
                        text="", session_id="", error=True, session_not_found=True
                    )
                return ClaudeResult(
                    text=event.get("result") or accumulated_text or "_(sin respuesta)_",
                    session_id=event.get("session_id", session_id or ""),
                    cost_usd=float(event.get("total_cost_usd") or 0),
                    error=bool(event.get("is_error")),
                )

        await proc.wait()
        try:
            await asyncio.wait_for(stderr_task, timeout=5)
        except Exception:
            pass
        err = b"".join(stderr_chunks).decode(errors="replace").strip()
        log.error("claude sin resultado. stderr: %s", err[:500])
        return ClaudeResult(
            text=f"❌ Sin respuesta de Claude.\n`{err[:300]}`"
            if err
            else "❌ Sin respuesta de Claude.",
            session_id=session_id or "",
            error=True,
        )

    try:
        return await asyncio.wait_for(_read(), timeout=TIMEOUT)
    except asyncio.TimeoutError:
        await _kill_proc()
        return ClaudeResult(
            text=f"⏱ Sin respuesta en {TIMEOUT}s.",
            session_id=session_id or "",
            error=True,
        )
    except asyncio.CancelledError:
        # /abort cancela la task; sin esto el subprocess seguiría corriendo
        await _kill_proc()
        raise
    finally:
        stderr_task.cancel()
        if proc.returncode is None:
            asyncio.create_task(proc.wait())

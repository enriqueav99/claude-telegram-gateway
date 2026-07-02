from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path

from telegram import Update
from telegram.ext import ContextTypes

from handlers.auth import require_auth
from modules import (
    chat_queue,
    claude_runner,
    cron_store,
    mcp_store,
    models_api,
    shortcut_store,
    status_writer,
    transcriber,
)
from modules.history_store import HistoryStore
from modules.session_store import SessionStore

log = logging.getLogger(__name__)

HELP_TEXT = (
    "*Claude Telegram Bot* 🤖\n"
    "\n"
    "Habla directamente con Claude Code desde Telegram\\. "
    "Claude tiene acceso completo al servidor: puede ejecutar comandos, "
    "leer archivos, ver logs, gestionar Docker, etc\\.\n"
    "\n"
    "*Uso básico*\n"
    "Escribe cualquier mensaje → va a la sesión activa\\.\n"
    "Puedes enviar imágenes, ficheros o notas de voz 🎤 \\(se transcriben "
    "automáticamente y la respuesta llega también en audio\\)\\.\n"
    "\n"
    "*Sesiones*\n"
    "/new — nueva sesión \\(auto\\-nombrada\\)\n"
    '/new `trabajo` — nueva sesión llamada "trabajo"\n'
    "/sessions — lista todas las sesiones\n"
    '/switch `trabajo` — cambia a la sesión "trabajo"\n'
    '/del `trabajo` — elimina la sesión "trabajo"\n'
    "/cost — coste acumulado por sesión\n"
    "\n"
    "*Control*\n"
    "/abort — cancela la respuesta en curso\n"
    "/tareas — muestra si hay una tarea en curso\n"
    "\n"
    "*Configuración por sesión*\n"
    "/model — ver modelo activo\n"
    "/model `<ID>` — cambiar modelo \\(usa /models para ver los IDs disponibles\\)\n"
    "/cd — ver directorio de trabajo de la sesión\n"
    "/cd `~/mi-repo` — cambiar directorio \\(por defecto: home\\)\n"
    "/safe `on`/`off` — modo seguro: Claude lee pero no ejecuta ni modifica\n"
    "/prompt — ver system prompt de la sesión\n"
    "/prompt `Responde siempre en inglés` — establecer system prompt\n"
    "/prompt clear — borrar system prompt\n"
    "\n"
    "*MCP Servers*\n"
    "/mcp — listar servidores MCP configurados\n"
    "/mcp add `nombre` `comando` \\[args\\] — añadir MCP\n"
    "/mcp del `nombre` — eliminar MCP\n"
    "\n"
    "*Tareas en background*\n"
    "/tarea `<prompt>` — ejecuta Claude sin bloquear el chat\\. Avisa al acabar\\. "
    "Hereda el modo seguro de la sesión activa\\.\n"
    "\n"
    "*Atajos*\n"
    "/atajo add `logs` `revisa los logs de docker` — guardar atajo\n"
    "/t `logs` — ejecutar atajo \\(admite texto extra\\)\n"
    "/atajo — listar, /atajo del `logs` — borrar\n"
    "\n"
    "*Prompts programados*\n"
    "/cron add `08:00` `<prompt>` — ejecutar cada día \\(hora UTC\\)\n"
    "/cron — listar, /cron del `<id>` — borrar\n"
    "\n"
    "*Búsqueda*\n"
    "/find `<texto>` — busca en el historial de respuestas guardadas\n"
    "\n"
    "*Sistema*\n"
    "/digest — ver hora del resumen diario\n"
    "/digest `09:30` — cambiar hora del resumen\n"
    "/restart — reinicia el bot\n"
    "\n"
    "*Notificaciones y ficheros*\n"
    "Claude puede avisarte cuando acabe una tarea larga\\:\n"
    "`cuando termines avísame con tg\\-notify`\n"
    "Y mandarte ficheros generados\\:\n"
    "`mándame el CSV con tg\\-send`\n"
    "\n"
    "*Modelos*\n"
    "Usa /models para ver los disponibles\\.\n"
    "\n"
    "*Notas*\n"
    '— Si no tienes sesión activa se crea "default" automáticamente\\.\n'
    "— El contexto persiste entre reinicios del servidor\\.\n"
    "— Si una sesión falla, usa /new para empezar una nueva\\."
)

MAX_MSG = 4000
EDIT_INTERVAL = 1.5


def _store(context: ContextTypes.DEFAULT_TYPE) -> SessionStore:
    return context.bot_data["store"]


def _to_tg_markdown(text: str) -> str:
    # Telegram Markdown V1 uses single * for bold; Claude emits **.
    # No tocar el interior de bloques/spans de código.
    parts = re.split(r"(```.*?```|`[^`\n]*`)", text, flags=re.DOTALL)
    return "".join(
        p if p.startswith("`") else p.replace("**", "*") for p in parts
    )


async def _edit_formatted(msg, text: str, reply_markup=None) -> bool:  # noqa: ANN001
    try:
        await msg.edit_text(
            _to_tg_markdown(text), parse_mode="Markdown", reply_markup=reply_markup
        )
        return True
    except Exception:
        pass
    try:
        await msg.edit_text(text, reply_markup=reply_markup)
        return True
    except Exception:
        return False


def _split(text: str) -> list[str]:
    if len(text) <= MAX_MSG:
        return [text]
    parts = []
    while text:
        parts.append(text[:MAX_MSG])
        text = text[MAX_MSG:]
    return parts


def _pages_keyboard(current: int, total: int, msg_id: int):  # noqa: ANN201
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    if total <= 1:
        return None
    row = []
    if current > 0:
        row.append(
            InlineKeyboardButton("◀", callback_data=f"page:{msg_id}:{current - 1}")
        )
    row.append(
        InlineKeyboardButton(f"{current + 1}/{total}", callback_data="page:noop:0")
    )
    if current < total - 1:
        row.append(
            InlineKeyboardButton("▶", callback_data=f"page:{msg_id}:{current + 1}")
        )
    return InlineKeyboardMarkup([row])


def _store_capped(context, bucket: str, key: str, value) -> None:  # noqa: ANN001
    data = context.bot_data.setdefault(bucket, {})
    data.pop(key, None)
    data[key] = value
    while len(data) > 100:
        data.pop(next(iter(data)))


def _store_pages(context, chat_id: str, msg_id: int, pages, footer) -> None:  # noqa: ANN001
    _store_capped(context, "pages", f"{chat_id}:{msg_id}", {"pages": pages, "footer": footer})


async def _keep_typing(chat, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await chat.send_action("typing")
        except Exception:
            pass
        await asyncio.sleep(4)


@require_auth
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "👋 Hola. Escríbeme cualquier cosa para hablar con Claude.\n\n"
        "Usa /new para crear una sesión con nombre, o empieza directamente.\n"
        "Usa /help para ver todos los comandos disponibles."
    )


@require_auth
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode="MarkdownV2")


@require_auth
async def new_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    name = (
        " ".join(context.args).strip() if context.args else _auto_name(store, chat_id)
    )

    if store.get(chat_id, name):
        await update.message.reply_text(
            f"Ya existe una sesión llamada *{name}*. Usa /switch {name}",
            parse_mode="Markdown",
        )
        return

    store.create(chat_id, name)
    await update.message.reply_text(
        f"✅ Sesión *{name}* creada y activa.", parse_mode="Markdown"
    )


@require_auth
async def sessions_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    sessions = store.list(chat_id)
    active = store.active_session(chat_id)

    if not sessions:
        await update.message.reply_text("No hay sesiones. Usa /new para crear una.")
        return

    lines = ["*Sesiones:*\n"]
    for s in sessions:
        marker = "▶" if active and s.name == active.name else "  "
        date = s.last_used_at[:10]
        has_id = "💬" if s.claude_session_id else "🆕"
        cost = f"  ${s.total_cost_usd:.4f}" if s.total_cost_usd else ""
        model_tag = f"  [{s.model}]" if s.model else ""
        lines.append(f"{marker} {has_id} `{s.name}` — {date}{cost}{model_tag}")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@require_auth
async def switch_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    name = " ".join(context.args).strip() if context.args else ""

    if not name:
        await update.message.reply_text("Uso: /switch <nombre>")
        return

    if store.switch(chat_id, name):
        await update.message.reply_text(
            f"✅ Sesión activa: *{name}*", parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            f"❌ No existe la sesión *{name}*.", parse_mode="Markdown"
        )


@require_auth
async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    name = " ".join(context.args).strip() if context.args else ""

    if not name:
        await update.message.reply_text("Uso: /del <nombre>")
        return

    if store.delete(chat_id, name):
        active = store.active_session(chat_id)
        suffix = f" Activa ahora: *{active.name}*" if active else " No quedan sesiones."
        await update.message.reply_text(
            f"🗑 Sesión *{name}* eliminada.{suffix}", parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            f"❌ No existe la sesión *{name}*.", parse_mode="Markdown"
        )


@require_auth
async def cost_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    sessions = [s for s in store.list(chat_id) if s.total_cost_usd]

    if not sessions:
        await update.message.reply_text("Sin coste registrado aún.")
        return

    lines = ["*Coste por sesión:*\n"]
    for s in sessions:
        lines.append(f"  `{s.name}` — ${s.total_cost_usd:.4f}")
    lines.append(f"\n*Total acumulado: ${store.total_cost(chat_id):.4f}*")

    daily = store.get_daily_cost(chat_id)
    limit = context.bot_data["config"].cost_limit_daily_usd
    if limit > 0:
        pct = daily / limit * 100
        lines.append(f"*Hoy: ${daily:.4f} / ${limit:.2f}* ({pct:.0f}%)")
    elif daily > 0:
        lines.append(f"*Hoy: ${daily:.4f}*")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@require_auth
async def abort_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = str(update.effective_chat.id)
    state = chat_queue.get(chat_id)
    if await state.abort():
        await update.message.reply_text("⛔ Abortando respuesta en curso...")
    else:
        await update.message.reply_text("No hay ninguna respuesta en curso.")


@require_auth
async def tareas_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = str(update.effective_chat.id)
    state = chat_queue.get(chat_id)
    if state.is_busy():
        await update.message.reply_text(
            "⚙️ Claude está procesando una respuesta ahora mismo.\n"
            "Usa /abort para cancelarla."
        )
    else:
        await update.message.reply_text("✅ Sin tareas en curso.")


@require_auth
async def model_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    session = store.active_session(chat_id)

    if session is None:
        await update.message.reply_text("No hay sesión activa. Usa /new primero.")
        return

    arg = " ".join(context.args).strip() if context.args else ""

    if not arg:
        model = session.model or "_(por defecto del sistema)_"
        await update.message.reply_text(
            f"Modelo actual en *{session.name}*: `{model}`", parse_mode="Markdown"
        )
        return

    store.set_field(chat_id, session.name, model=arg)
    await update.message.reply_text(
        f"✅ Modelo de *{session.name}* → `{arg}`", parse_mode="Markdown"
    )


@require_auth
async def prompt_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    session = store.active_session(chat_id)

    if session is None:
        await update.message.reply_text("No hay sesión activa. Usa /new primero.")
        return

    arg = " ".join(context.args).strip() if context.args else ""

    if not arg:
        prompt = session.system_prompt or "_(ninguno)_"
        await update.message.reply_text(
            f"System prompt de *{session.name}*:\n{prompt}", parse_mode="Markdown"
        )
        return

    if arg.lower() == "clear":
        store.set_field(chat_id, session.name, system_prompt="")
        await update.message.reply_text(
            f"🗑 System prompt de *{session.name}* borrado.", parse_mode="Markdown"
        )
        return

    store.set_field(chat_id, session.name, system_prompt=arg)
    await update.message.reply_text(
        f"✅ System prompt de *{session.name}* actualizado.", parse_mode="Markdown"
    )


@require_auth
async def mcp_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await _mcp_cmd_impl(update, context)
    except mcp_store.SettingsError as exc:
        await update.message.reply_text(f"❌ {exc}")


async def _mcp_cmd_impl(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []

    if not args:
        servers = mcp_store.list_servers()
        if not servers:
            await update.message.reply_text(
                "No hay MCP servers configurados.\n\nUsa: `/mcp add <nombre> <comando> [args...]`",
                parse_mode="Markdown",
            )
            return
        lines = ["*MCP Servers:*\n"]
        for name, cfg in servers.items():
            cmd_str = cfg.get("command", "")
            srv_args = " ".join(cfg.get("args", []))
            full_cmd = f"{cmd_str} {srv_args}".strip()
            lines.append(f"  `{name}` — `{full_cmd}`")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return

    subcmd = args[0].lower()

    if subcmd == "add":
        if len(args) < 3:
            await update.message.reply_text(
                "Uso: `/mcp add <nombre> <comando> [args...]`", parse_mode="Markdown"
            )
            return
        name = args[1]
        command = args[2]
        srv_args = args[3:]
        mcp_store.add_server(name, command, srv_args or None)
        await update.message.reply_text(
            f"✅ MCP `{name}` añadido.", parse_mode="Markdown"
        )

    elif subcmd == "del":
        if len(args) < 2:
            await update.message.reply_text(
                "Uso: `/mcp del <nombre>`", parse_mode="Markdown"
            )
            return
        name = args[1]
        if mcp_store.delete_server(name):
            await update.message.reply_text(
                f"🗑 MCP `{name}` eliminado.", parse_mode="Markdown"
            )
        else:
            await update.message.reply_text(
                f"❌ No existe el MCP `{name}`.", parse_mode="Markdown"
            )

    else:
        await update.message.reply_text(
            "Subcomandos: `add`, `del`\nSin argumentos para listar.",
            parse_mode="Markdown",
        )


@require_auth
async def digest_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    arg = " ".join(context.args).strip() if context.args else ""
    current = context.bot_data.get(
        "digest_time", context.bot_data["config"].digest_time
    )

    if not arg:
        await update.message.reply_text(
            f"Resumen diario a las *{current}* UTC.\nUsa `/digest HH:MM` para cambiarlo.",
            parse_mode="Markdown",
        )
        return

    try:
        h, m = arg.split(":")
        assert 0 <= int(h) <= 23 and 0 <= int(m) <= 59
    except Exception:
        await update.message.reply_text("Formato inválido. Usa HH:MM (ej. `09:30`).")
        return

    context.bot_data["digest_time"] = arg
    _reschedule_digest(context, arg)
    await update.message.reply_text(
        f"✅ Resumen diario reprogramado a las *{arg}* UTC.", parse_mode="Markdown"
    )


def _reschedule_digest(context: ContextTypes.DEFAULT_TYPE, time_str: str) -> None:
    jq = context.application.job_queue
    for job in jq.get_jobs_by_name("daily_digest"):
        job.schedule_removal()
    h, m = (int(x) for x in time_str.split(":"))
    from datetime import time as dtime

    jq.run_daily(_daily_digest_job, time=dtime(h, m), name="daily_digest")


async def _daily_digest_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    store: SessionStore = context.bot_data["store"]
    config = context.bot_data["config"]

    for chat_id in config.allowed_users:
        sessions = store.list(str(chat_id))
        total = store.total_cost(str(chat_id))
        active = store.active_session(str(chat_id))

        lines = ["📊 *Resumen diario — Claude Bot*\n"]
        lines.append(f"Sesiones: {len(sessions)}")
        if active:
            lines.append(f"Sesión activa: `{active.name}`")
        if total:
            lines.append(f"Coste total acumulado: `${total:.4f}`")
        else:
            lines.append("Sin coste acumulado.")

        try:
            await context.bot.send_message(
                chat_id=chat_id, text="\n".join(lines), parse_mode="Markdown"
            )
        except Exception:
            pass


@require_auth
async def restart_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("♻️ Reiniciando en 2 segundos...")
    await cancel_in_flight(context.bot_data)
    bot_dir = Path(__file__).parent.parent
    subprocess.Popen(
        ["bash", "-c", f"sleep 2 && bash '{bot_dir}/start.sh'"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # os._exit no ejecuta los finally de bot.py; limpiar el PID file aquí
    (bot_dir / "data" / "bot.pid").unlink(missing_ok=True)
    os._exit(0)


async def _run_and_reply(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    file_path: Path | None = None,
) -> str | None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    state = chat_queue.get(chat_id)

    async def _reply_busy() -> None:
        if file_path:
            file_path.unlink(missing_ok=True)
        await update.message.reply_text(
            "⏳ Ocupado procesando la respuesta anterior. Usa /abort para cancelarla."
        )

    if state.is_busy():
        await _reply_busy()
        return None

    session = store.active_session(chat_id)
    if session is None:
        session = store.create(chat_id, "default")

    # Adquirir sin bloquear: si otro mensaje ganó la carrera, avisar en vez de encolar
    try:
        await asyncio.wait_for(state.lock.acquire(), timeout=0.1)
    except asyncio.TimeoutError:
        await _reply_busy()
        return None

    try:
        stop_typing = asyncio.Event()
        typing_task = asyncio.create_task(
            _keep_typing(update.effective_chat, stop_typing)
        )
        await update.effective_chat.send_action("typing")

        sent_msg = await update.message.reply_text("·")
        last_edit = 0.0
        partial_text = ""
        tool_lines: list[str] = []

        async def _refresh(force: bool = False) -> None:
            nonlocal last_edit
            now = asyncio.get_event_loop().time()
            if not force and now - last_edit < EDIT_INTERVAL:
                return
            parts = []
            if tool_lines:
                parts.append("\n".join(tool_lines[-5:]))
            if partial_text:
                parts.append(partial_text)
            display = "\n\n".join(parts) or "·"
            # Show the tail so the user sees what Claude is currently writing
            if len(display) > MAX_MSG:
                display = display[-MAX_MSG:]
            try:
                await sent_msg.edit_text(display)
                last_edit = now
            except Exception:
                pass

        async def on_text(partial: str) -> None:
            nonlocal partial_text
            partial_text = partial
            await _refresh()

        async def on_tool(description: str) -> None:
            nonlocal partial_text
            tool_lines.append(description)
            # A tool call starts a new assistant turn; clear stale partial text
            partial_text = ""
            await _refresh()

        message = text
        if file_path:
            message = (
                f"{text}\n\n[fichero adjunto en: {file_path}]"
                if text
                else f"[fichero adjunto en: {file_path}]"
            )

        runner_task = asyncio.create_task(
            claude_runner.run(
                message=message,
                session_id=session.claude_session_id or None,
                on_text=on_text,
                on_tool=on_tool,
                model=session.model or None,
                system_prompt=session.system_prompt or None,
                cwd=session.cwd or None,
                safe=session.safe,
            )
        )
        state.current_task = runner_task

        try:
            result = await runner_task
        except asyncio.CancelledError:
            stop_typing.set()
            typing_task.cancel()
            if file_path and file_path.exists():
                file_path.unlink(missing_ok=True)
            try:
                await sent_msg.edit_text("⛔ Respuesta cancelada.")
            except Exception:
                pass
            return None
        finally:
            stop_typing.set()
            typing_task.cancel()
            if file_path and file_path.exists():
                file_path.unlink(missing_ok=True)
            state.current_task = None
    finally:
        state.lock.release()

    if result.session_id and result.session_id != session.claude_session_id:
        store.update_claude_id(chat_id, session.name, result.session_id)
    if result.cost_usd:
        store.add_cost(chat_id, session.name, result.cost_usd)
        limit = context.bot_data["config"].cost_limit_daily_usd
        if limit > 0:
            daily = store.add_daily_cost(chat_id, result.cost_usd)
            if daily >= limit:
                pct = daily / limit * 100
                await update.message.reply_text(
                    f"⚠️ *Límite de coste diario alcanzado*: ${daily:.4f} / ${limit:.2f} ({pct:.0f}%)",
                    parse_mode="Markdown",
                )

    history: HistoryStore = context.bot_data.get("history")
    if history and text:
        history.add(chat_id, session.name, text, result.text)

    sessions = store.list(chat_id)
    status_writer.write(session_count=len(sessions), active_sessions=1)

    footer = f"\n\n[sesión: {session.name}]"
    pages = _split(result.text)

    if len(pages) == 1:
        keyboard = _pages_keyboard(0, 1, sent_msg.message_id)
        if not await _edit_formatted(sent_msg, pages[0] + footer, reply_markup=keyboard):
            await update.message.reply_text(
                pages[0] + footer, reply_markup=_pages_keyboard(0, 1, 0)
            )
    else:
        # Store pages keyed by message id so the callback can retrieve them
        _store_pages(context, chat_id, sent_msg.message_id, pages, footer)
        keyboard = _pages_keyboard(0, len(pages), sent_msg.message_id)
        if not await _edit_formatted(sent_msg, pages[0], reply_markup=keyboard):
            new_msg = await update.message.reply_text(pages[0], reply_markup=keyboard)
            context.bot_data["pages"].pop(f"{chat_id}:{sent_msg.message_id}", None)
            _store_pages(context, chat_id, new_msg.message_id, pages, footer)

    return result.text if not result.error else None


@require_auth
async def tarea_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    prompt = " ".join(context.args).strip() if context.args else ""
    if not prompt:
        await update.message.reply_text(
            "Uso: /tarea <prompt>\n\nEjecuta Claude en background sin bloquear el chat. "
            "No usa historial de sesión — ideal para tareas independientes."
        )
        return

    chat_id = str(update.effective_chat.id)
    bg_tasks: dict[str, list] = context.bot_data.setdefault("bg_tasks", {})
    active = [t for t in bg_tasks.get(chat_id, []) if not t.done()]
    if len(active) >= 3:
        await update.message.reply_text(
            "⚠️ Ya hay 3 tareas en curso. Espera a que terminen."
        )
        return

    session = _store(context).active_session(chat_id)
    safe = session.safe if session else False

    conf_msg = await update.message.reply_text(
        "🔄 Tarea iniciada, te aviso cuando acabe..."
        + (" (modo seguro)" if safe else "")
    )

    async def _bg() -> None:
        try:
            result = await claude_runner.run(message=prompt, safe=safe)
        except Exception as exc:
            try:
                await conf_msg.edit_text(f"❌ Error en tarea: {exc}")
            except Exception:
                pass
            return

        footer = "\n\n[tarea]"
        pages = _split(result.text)
        if len(pages) == 1:
            if not await _edit_formatted(conf_msg, pages[0] + footer):
                await context.bot.send_message(
                    chat_id=int(chat_id), text=pages[0] + footer
                )
        else:
            _store_pages(context, chat_id, conf_msg.message_id, pages, footer)
            keyboard = _pages_keyboard(0, len(pages), conf_msg.message_id)
            if not await _edit_formatted(conf_msg, pages[0], reply_markup=keyboard):
                new_msg = await context.bot.send_message(
                    chat_id=int(chat_id), text=pages[0], reply_markup=keyboard
                )
                context.bot_data["pages"].pop(f"{chat_id}:{conf_msg.message_id}", None)
                _store_pages(context, chat_id, new_msg.message_id, pages, footer)

    task = asyncio.create_task(_bg())
    bg_tasks.setdefault(chat_id, []).append(task)
    bg_tasks[chat_id] = [t for t in bg_tasks[chat_id] if not t.done() or t is task]


@require_auth
async def find_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(context.args).strip() if context.args else ""
    if len(query) < 2:
        await update.message.reply_text("Uso: /find <texto>  (mínimo 2 caracteres)")
        return

    chat_id = str(update.effective_chat.id)
    history: HistoryStore = context.bot_data.get("history")
    if not history:
        await update.message.reply_text("Historial no disponible.")
        return

    results = history.search(chat_id, query)
    if not results:
        await update.message.reply_text(
            f"Sin resultados para `{query}`.", parse_mode="Markdown"
        )
        return

    lines = [f"🔍 *{len(results)} resultado(s) para* `{query}`:\n"]
    for e in results:
        date = e.ts[:10]
        q_short = e.q[:80] + ("…" if len(e.q) > 80 else "")
        a_short = e.a[:160] + ("…" if len(e.a) > 160 else "")
        lines.append(f"📅 *{date}* — `{e.session}`")
        lines.append(f"*Q:* {q_short}")
        lines.append(f"*A:* {a_short}")
        lines.append("")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@require_auth
async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text or ""
    await _run_and_reply(update, context, text)


@require_auth
async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    photo = update.message.photo[-1]
    caption = update.message.caption or ""
    tg_file = await photo.get_file()
    tmp = tempfile.NamedTemporaryFile(
        delete=False, suffix=".jpg", dir=Path.home(), prefix="tg_img_"
    )
    tmp.close()
    img_path = Path(tmp.name)
    await tg_file.download_to_drive(img_path)
    await _run_and_reply(update, context, caption, file_path=img_path)


@require_auth
async def voice_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    voice = update.message.voice or update.message.audio
    if voice is None:
        return

    tg_file = await voice.get_file()
    tmp = tempfile.NamedTemporaryFile(
        delete=False, suffix=".oga", dir=Path.home(), prefix="tg_voice_"
    )
    tmp.close()
    audio_path = Path(tmp.name)
    await tg_file.download_to_drive(audio_path)

    status_msg = await update.message.reply_text("🎤 Transcribiendo...")
    try:
        text = await transcriber.transcribe(audio_path)
    except Exception as exc:
        log.exception("Error transcribiendo audio")
        await status_msg.edit_text(f"❌ Error al transcribir: {exc}")
        return
    finally:
        audio_path.unlink(missing_ok=True)

    if not text:
        await status_msg.edit_text("❌ No se detectó voz en el audio.")
        return

    await status_msg.edit_text(f"🎤 «{text}»")
    response = await _run_and_reply(update, context, text)

    if response:
        from modules import tts

        try:
            ogg_path = await tts.synthesize(response)
        except Exception:
            log.exception("Error en TTS")
            return
        if ogg_path:
            try:
                with ogg_path.open("rb") as f:
                    await update.message.reply_voice(voice=f)
            finally:
                ogg_path.unlink(missing_ok=True)


@require_auth
async def file_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    doc = update.message.document
    caption = update.message.caption or ""
    tg_file = await doc.get_file()
    suffix = Path(doc.file_name or "file").suffix or ".bin"
    tmp = tempfile.NamedTemporaryFile(
        delete=False, suffix=suffix, dir=Path.home(), prefix="tg_file_"
    )
    tmp.close()
    dl_path = Path(tmp.name)
    await tg_file.download_to_drive(dl_path)
    await _run_and_reply(update, context, caption, file_path=dl_path)


@require_auth
async def page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")

    if parts[1] == "noop":
        await query.answer()
        return

    msg_id = int(parts[1])
    page_num = int(parts[2])
    chat_id = str(update.effective_chat.id)
    page_key = f"{chat_id}:{msg_id}"

    data = context.bot_data.get("pages", {}).get(page_key)
    if not data:
        await query.answer(
            "Páginas no disponibles (reiniciado el bot)", show_alert=True
        )
        return

    pages = data["pages"]
    footer = data["footer"]
    is_last = page_num == len(pages) - 1
    text = pages[page_num] + (footer if is_last else "")
    keyboard = _pages_keyboard(page_num, len(pages), msg_id)

    try:
        await query.edit_message_text(
            _to_tg_markdown(text), parse_mode="Markdown", reply_markup=keyboard
        )
    except Exception:
        try:
            await query.edit_message_text(text, reply_markup=keyboard)
        except Exception:
            pass
    await query.answer()


async def _cron_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    job_data = context.job.data
    chat_id = job_data["chat_id"]
    prompt = job_data["prompt"]

    try:
        result = await claude_runner.run(message=prompt)
        text = result.text
    except Exception as exc:
        text = f"❌ Error en cron #{job_data['id']}: {exc}"

    header = f"⏰ *Cron #{job_data['id']}* ({job_data['time']})\n\n"
    for page in _split(header + text):
        try:
            await context.bot.send_message(
                chat_id=int(chat_id), text=_to_tg_markdown(page), parse_mode="Markdown"
            )
        except Exception:
            try:
                await context.bot.send_message(chat_id=int(chat_id), text=page)
            except Exception:
                pass


def schedule_cron_job(job_queue, job: dict) -> None:  # noqa: ANN001
    from datetime import time as dtime

    h, m = (int(x) for x in job["time"].split(":"))
    job_queue.run_daily(
        _cron_job, time=dtime(h, m), name=f"cronp_{job['id']}", data=job
    )


@require_auth
async def cron_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = str(update.effective_chat.id)
    args = context.args or []

    if not args:
        jobs = cron_store.list_jobs(chat_id)
        if not jobs:
            await update.message.reply_text(
                "No hay prompts programados.\n\n"
                "Usa: `/cron add HH:MM <prompt>` (hora UTC)",
                parse_mode="Markdown",
            )
            return
        lines = ["*Prompts programados (UTC):*\n"]
        for j in jobs:
            short = j["prompt"][:60] + ("…" if len(j["prompt"]) > 60 else "")
            lines.append(f"  `#{j['id']}` {j['time']} — {short}")
        lines.append("\nElimina con `/cron del <id>`")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return

    subcmd = args[0].lower()

    if subcmd == "add":
        if len(args) < 3:
            await update.message.reply_text(
                "Uso: `/cron add HH:MM <prompt>`", parse_mode="Markdown"
            )
            return
        time_str = args[1]
        try:
            h, m = time_str.split(":")
            assert 0 <= int(h) <= 23 and 0 <= int(m) <= 59
        except Exception:
            await update.message.reply_text("Hora inválida. Formato HH:MM (UTC).")
            return
        prompt = " ".join(args[2:])
        job = cron_store.add(chat_id, time_str, prompt)
        schedule_cron_job(context.application.job_queue, job)
        await update.message.reply_text(
            f"✅ Cron `#{job['id']}` programado a las *{time_str}* UTC.",
            parse_mode="Markdown",
        )

    elif subcmd == "del":
        if len(args) < 2 or not args[1].lstrip("#").isdigit():
            await update.message.reply_text(
                "Uso: `/cron del <id>`", parse_mode="Markdown"
            )
            return
        job_id = int(args[1].lstrip("#"))
        if cron_store.delete(chat_id, job_id):
            for j in context.application.job_queue.get_jobs_by_name(f"cronp_{job_id}"):
                j.schedule_removal()
            await update.message.reply_text(
                f"🗑 Cron `#{job_id}` eliminado.", parse_mode="Markdown"
            )
        else:
            await update.message.reply_text(
                f"❌ No existe el cron `#{job_id}`.", parse_mode="Markdown"
            )

    else:
        await update.message.reply_text(
            "Subcomandos: `add`, `del`\nSin argumentos para listar.",
            parse_mode="Markdown",
        )


@require_auth
async def atajo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = str(update.effective_chat.id)
    args = context.args or []

    if not args:
        shortcuts = shortcut_store.list_shortcuts(chat_id)
        if not shortcuts:
            await update.message.reply_text(
                "No hay atajos.\n\nUsa: `/atajo add <nombre> <prompt>`",
                parse_mode="Markdown",
            )
            return
        lines = ["*Atajos:*\n"]
        for name, prompt in shortcuts.items():
            short = prompt[:60] + ("…" if len(prompt) > 60 else "")
            lines.append(f"  `{name}` — {short}")
        lines.append("\nEjecuta con `/t <nombre>`")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return

    subcmd = args[0].lower()

    if subcmd == "add":
        if len(args) < 3:
            await update.message.reply_text(
                "Uso: `/atajo add <nombre> <prompt>`", parse_mode="Markdown"
            )
            return
        name = args[1]
        prompt = " ".join(args[2:])
        shortcut_store.add(chat_id, name, prompt)
        await update.message.reply_text(
            f"✅ Atajo `{name}` guardado. Ejecútalo con `/t {name}`",
            parse_mode="Markdown",
        )

    elif subcmd == "del":
        if len(args) < 2:
            await update.message.reply_text(
                "Uso: `/atajo del <nombre>`", parse_mode="Markdown"
            )
            return
        if shortcut_store.delete(chat_id, args[1]):
            await update.message.reply_text(
                f"🗑 Atajo `{args[1]}` eliminado.", parse_mode="Markdown"
            )
        else:
            await update.message.reply_text(
                f"❌ No existe el atajo `{args[1]}`.", parse_mode="Markdown"
            )

    else:
        await update.message.reply_text(
            "Subcomandos: `add`, `del`\nSin argumentos para listar.",
            parse_mode="Markdown",
        )


@require_auth
async def t_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = str(update.effective_chat.id)
    args = context.args or []

    if not args:
        await update.message.reply_text(
            "Uso: `/t <nombre> [texto extra]`\nLista los atajos con /atajo",
            parse_mode="Markdown",
        )
        return

    prompt = shortcut_store.get(chat_id, args[0])
    if prompt is None:
        await update.message.reply_text(
            f"❌ No existe el atajo `{args[0]}`. Lista con /atajo",
            parse_mode="Markdown",
        )
        return

    extra = " ".join(args[1:]).strip()
    if extra:
        prompt = f"{prompt}\n\n{extra}"
    await _run_and_reply(update, context, prompt)


@require_auth
async def safe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    session = store.active_session(chat_id)

    if session is None:
        await update.message.reply_text("No hay sesión activa. Usa /new primero.")
        return

    arg = " ".join(context.args).strip().lower() if context.args else ""

    if arg not in ("on", "off"):
        estado = "🔒 activado" if session.safe else "🔓 desactivado"
        await update.message.reply_text(
            f"Modo seguro en *{session.name}*: {estado}\n"
            "Usa `/safe on` o `/safe off`.\n\n"
            "_Con el modo seguro Claude puede leer pero no ejecutar comandos "
            "ni modificar ficheros._",
            parse_mode="Markdown",
        )
        return

    store.set_field(chat_id, session.name, safe=(arg == "on"))
    estado = "🔒 activado" if arg == "on" else "🔓 desactivado"
    await update.message.reply_text(
        f"Modo seguro {estado} en *{session.name}*.", parse_mode="Markdown"
    )


@require_auth
async def cd_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    store = _store(context)
    chat_id = str(update.effective_chat.id)
    session = store.active_session(chat_id)

    if session is None:
        await update.message.reply_text("No hay sesión activa. Usa /new primero.")
        return

    arg = " ".join(context.args).strip() if context.args else ""

    if not arg:
        current = session.cwd or str(Path.home())
        await update.message.reply_text(
            f"Directorio de *{session.name}*: `{current}`\n"
            "Usa `/cd <ruta>` para cambiarlo o `/cd ~` para volver al home.",
            parse_mode="Markdown",
        )
        return

    path = Path(arg).expanduser()
    if not path.is_absolute():
        path = Path.home() / path
    path = path.resolve()

    if not path.is_dir():
        await update.message.reply_text(
            f"❌ No existe el directorio `{path}`.", parse_mode="Markdown"
        )
        return

    cwd = "" if path == Path.home() else str(path)
    store.set_field(chat_id, session.name, cwd=cwd)
    await update.message.reply_text(
        f"✅ Directorio de *{session.name}* → `{path}`", parse_mode="Markdown"
    )


@require_auth
async def models_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        models = await models_api.fetch_models()
    except Exception as exc:
        log.warning("Error fetching models: %s", exc)
        await update.message.reply_text(f"❌ Error al obtener la lista: `{exc}`", parse_mode="Markdown")
        return

    lines = ["*Modelos disponibles:*\n"]
    for m in models:
        lines.append(f"• `{m.id}`")
    lines.append("\nUsa `/model <ID>` para cambiar\\.")

    await update.message.reply_text("\n".join(lines), parse_mode="MarkdownV2")


async def cancel_in_flight(bot_data: dict) -> None:
    """Cancel any running claude subprocess (foreground or /tarea) so shutdown
    or /restart doesn't orphan it — mirrors what /abort already does."""
    tasks = [
        s.current_task
        for s in chat_queue.all_states()
        if s.current_task and not s.current_task.done()
    ]
    for lst in bot_data.get("bg_tasks", {}).values():
        tasks += [t for t in lst if not t.done()]
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def _auto_name(store: SessionStore, chat_id: str) -> str:
    existing = {s.name for s in store.list(chat_id)}
    i = 1
    while f"sesion-{i}" in existing:
        i += 1
    return f"sesion-{i}"

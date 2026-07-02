"""Claude Telegram Bot — gateway de Claude Code via Telegram."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import stat
import sys
from datetime import time as dtime
from pathlib import Path

from aiohttp import web
from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import BotConfig
from handlers import claude as claude_handler
from modules import alert_server, status_writer
from modules.history_store import HistoryStore
from modules.session_store import SessionStore

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("bot")

PID_FILE = Path("data/bot.pid")


def _acquire_lock() -> None:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    if PID_FILE.exists():
        try:
            existing = int(PID_FILE.read_text().strip())
            os.kill(existing, 0)
            print(
                f"ERROR: bot ya corriendo con PID {existing}. Usa `kill {existing}` para pararlo."
            )
            sys.exit(1)
        except (ProcessLookupError, ValueError):
            pass
    PID_FILE.write_text(str(os.getpid()))


def _release_lock() -> None:
    PID_FILE.unlink(missing_ok=True)


def _install_tools() -> None:
    bin_dir = Path.home() / "bin"
    if not bin_dir.is_dir():
        return
    for tool in ("tg-notify", "tg-send"):
        src = Path(__file__).parent / "tools" / tool
        dst = bin_dir / tool
        try:
            dst.write_bytes(src.read_bytes())
            dst.chmod(dst.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
            log.info("%s instalado en %s", tool, dst)
        except Exception as e:
            log.warning("No se pudo instalar %s: %s", tool, e)


async def _on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Excepción no capturada en un handler", exc_info=context.error)
    if isinstance(update, Update) and update.effective_chat:
        try:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="⚠️ Error inesperado procesando tu mensaje. Revisa data/bot.log.",
            )
        except Exception:
            pass


async def _start_alert_server(
    port: int, app: Application, config: BotConfig
) -> web.AppRunner:
    async def on_alert(header: str, body: str) -> None:
        prompt = (
            f"Se ha recibido una alerta del sistema de monitoreo:\n\n"
            f"{header}\n{body}\n\n"
            f"Analiza brevemente la alerta e indica si requiere acción inmediata."
        )
        from modules import claude_runner

        # Contenido no autenticado de fuera (Grafana/Alertmanager/etc.): nunca
        # con --dangerously-skip-permissions.
        result = await claude_runner.run(message=prompt, safe=True)
        text = f"{header}\n\n{result.text}"
        for chat_id in config.allowed_users:
            try:
                await app.bot.send_message(
                    chat_id=chat_id, text=text, parse_mode="Markdown"
                )
            except Exception:
                # Markdown inválido no debe perder la alerta: reintento en plano
                try:
                    await app.bot.send_message(chat_id=chat_id, text=text)
                except Exception:
                    log.exception("No se pudo entregar la alerta a %s", chat_id)

    aio_app = alert_server.build_app(on_alert)
    runner = web.AppRunner(aio_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    log.info("Alert webhook server escuchando en :%d", port)
    return runner


async def main() -> None:
    config = BotConfig.load()
    logging.getLogger().setLevel(config.log_level)

    _install_tools()

    store = SessionStore()
    history = HistoryStore()
    app = Application.builder().token(config.token).build()
    app.bot_data.update(
        {
            "config": config,
            "store": store,
            "history": history,
            "digest_time": config.digest_time,
        }
    )

    app.add_handler(CommandHandler("start", claude_handler.start_cmd))
    app.add_handler(CommandHandler("help", claude_handler.help_cmd))
    app.add_handler(CommandHandler("new", claude_handler.new_cmd))
    app.add_handler(CommandHandler("sessions", claude_handler.sessions_cmd))
    app.add_handler(CommandHandler("switch", claude_handler.switch_cmd))
    app.add_handler(CommandHandler("del", claude_handler.del_cmd))
    app.add_handler(CommandHandler("cost", claude_handler.cost_cmd))
    app.add_handler(CommandHandler("abort", claude_handler.abort_cmd))
    app.add_handler(CommandHandler("tareas", claude_handler.tareas_cmd))
    app.add_handler(CommandHandler("model", claude_handler.model_cmd))
    app.add_handler(CommandHandler("prompt", claude_handler.prompt_cmd))
    app.add_handler(CommandHandler("mcp", claude_handler.mcp_cmd))
    app.add_handler(CommandHandler("tarea", claude_handler.tarea_cmd))
    app.add_handler(CommandHandler("find", claude_handler.find_cmd))
    app.add_handler(CommandHandler("models", claude_handler.models_cmd))
    app.add_handler(CommandHandler("cd", claude_handler.cd_cmd))
    app.add_handler(CommandHandler("safe", claude_handler.safe_cmd))
    app.add_handler(CommandHandler("atajo", claude_handler.atajo_cmd))
    app.add_handler(CommandHandler("t", claude_handler.t_cmd))
    app.add_handler(CommandHandler("cron", claude_handler.cron_cmd))
    app.add_handler(CommandHandler("digest", claude_handler.digest_cmd))
    app.add_handler(CommandHandler("restart", claude_handler.restart_cmd))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, claude_handler.message_handler)
    )
    app.add_handler(MessageHandler(filters.PHOTO, claude_handler.photo_handler))
    app.add_handler(
        MessageHandler(filters.VOICE | filters.AUDIO, claude_handler.voice_handler)
    )
    app.add_handler(MessageHandler(filters.Document.ALL, claude_handler.file_handler))
    app.add_handler(
        CallbackQueryHandler(claude_handler.page_callback, pattern=r"^page:")
    )
    app.add_error_handler(_on_error)

    h, m = (int(x) for x in config.digest_time.split(":"))
    app.job_queue.run_daily(
        claude_handler._daily_digest_job, time=dtime(h, m), name="daily_digest"
    )

    from modules import cron_store

    for job in cron_store.list_jobs():
        claude_handler.schedule_cron_job(app.job_queue, job)
        log.info("Cron #%d programado a las %s", job["id"], job["time"])

    status_writer.write(session_count=0, active_sessions=0)
    log.info("Bot iniciado")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass  # e.g. Windows

    webhook_runner = None
    try:
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=True)

        if config.webhook_port:
            webhook_runner = await _start_alert_server(config.webhook_port, app, config)

        for chat_id in config.allowed_users:
            try:
                await app.bot.send_message(
                    chat_id=chat_id, text="✅ Bot reiniciado y listo."
                )
            except Exception:
                pass

        await stop_event.wait()
        log.info("Señal de parada recibida, apagando...")
    finally:
        # Sin esto, un SIGTERM (p.ej. systemctl stop/restart) mataría el
        # proceso dejando el subproceso `claude` en curso huérfano.
        await claude_handler.cancel_in_flight(app.bot_data)
        if webhook_runner:
            await webhook_runner.cleanup()
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


if __name__ == "__main__":
    _acquire_lock()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Bot detenido")
    finally:
        _release_lock()

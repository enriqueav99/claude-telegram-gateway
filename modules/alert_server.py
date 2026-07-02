"""Webhook server: receives Alertmanager/Grafana alerts and forwards them to Claude."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from aiohttp import web

log = logging.getLogger(__name__)

AlertCallback = Callable[[str, str], Awaitable[None]]


def _fmt_alertmanager(data: dict) -> list[tuple[str, str]]:
    results = []
    for alert in data.get("alerts", []):
        status = alert.get("status", "unknown")
        labels = alert.get("labels", {})
        annotations = alert.get("annotations", {})
        name = labels.get("alertname", "Alerta")
        summary = annotations.get("summary", annotations.get("message", ""))
        severity = labels.get("severity", "")
        tag = "🔴" if status == "firing" else "✅"
        header = (
            f"{tag} *{name}*" + (f" [{severity}]" if severity else "") + f" — {status}"
        )
        body = "\n".join(f"{k}: {v}" for k, v in labels.items() if k != "alertname")
        if summary:
            body = f"_{summary}_\n" + body
        results.append((header, body))
    return results


def _fmt_grafana(data: dict) -> list[tuple[str, str]]:
    status = data.get("status", "unknown")
    title = data.get("title", "Alerta Grafana")
    message = data.get("message", "")
    tag = "🔴" if status == "firing" else "✅"
    header = f"{tag} *{title}* — {status}"
    return [(header, message)]


def build_app(on_alert: AlertCallback) -> web.Application:
    app = web.Application()

    async def handle_alertmanager(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            return web.Response(status=400)
        for header, body in _fmt_alertmanager(data):
            try:
                await on_alert(header, body)
            except Exception:
                log.exception("Error procesando alerta de Alertmanager")
        return web.Response(status=200)

    async def handle_grafana(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            return web.Response(status=400)
        for header, body in _fmt_grafana(data):
            try:
                await on_alert(header, body)
            except Exception:
                log.exception("Error procesando alerta de Grafana")
        return web.Response(status=200)

    app.router.add_post("/alert", handle_alertmanager)
    app.router.add_post("/grafana", handle_grafana)
    return app

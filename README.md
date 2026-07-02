# claude-telegram-bot

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)
[![Telegram](https://img.shields.io/badge/Telegram-bot-26A5E4?logo=telegram&logoColor=white)](https://core.telegram.org/bots)
[![Claude Code](https://img.shields.io/badge/Claude-Code-orange?logo=anthropic&logoColor=white)](https://claude.ai/code)

**A Telegram gateway for [Claude Code](https://claude.ai/code).** Talk to Claude from your phone, run terminal commands, manage files, get monitoring alerts — all from a Telegram chat on any device.

```
You → Telegram → claude-telegram-bot → claude CLI → your server
                                                   ↓
                               response + tool output ← ←
```

> **🤖 AI disclosure:** this is an AI tool — it's a gateway that gives an AI model (Claude) shell access to your server, by design. The codebase itself was also built primarily with AI assistance (Claude Code). Read the code and the security notes below before running it anywhere that matters.

---

## Features

- 💬 **Persistent sessions** — conversations survive bot and server restarts
- 🔀 **Multiple sessions** per user — switch between `work`, `homelab`, `personal` contexts
- 🎤 **Voice input** — send a voice note, get a voice reply (faster-whisper + piper-tts)
- 🖼️ **Images & files** — attach screenshots or docs and ask Claude about them
- ⏱️ **Background tasks** — `/tarea` runs Claude without blocking the chat
- ⏰ **Scheduled prompts** — `/cron` sends a prompt at a fixed time every day
- 🔌 **MCP management** — add/remove MCP servers without touching config files
- 🚨 **Webhook alerts** — monitoring tools (Grafana, Alertmanager) POST alerts; Claude analyses them and forwards the summary to you
- 💰 **Cost tracking** — per-session spend + optional daily cap
- 🔒 **Safe mode** — read-only mode where Claude can inspect but not modify anything
- 🛠️ **`tg-notify` / `tg-send`** — shell tools Claude can use to proactively push messages or files to you when a long task finishes

---

## How it works

Every message is passed to the Claude Code CLI in headless mode:

```
claude -p "<your message>" --resume <session_id> --output-format stream-json --verbose
```

Claude streams its response back as JSON events; the bot edits a single Telegram message in real time as text arrives and shows tool calls (shell commands, file reads, etc.) as they happen. Sessions are stored in `data/sessions.json` and survive restarts.

> **Security note:** By default the bot runs Claude with `--dangerously-skip-permissions`, which means Claude can execute any command on the server without asking for confirmation. Only grant access to users you trust completely.

---

## Requirements

- **[Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code/overview)** — installed and authenticated (`claude` must be in `$PATH`)
- **Python 3.11+**
- A **Telegram bot token** — create one with [@BotFather](https://t.me/BotFather)
- Your **Telegram user ID** — get it from [@userinfobot](https://t.me/userinfobot)

Optional:
- **faster-whisper** — for voice transcription (auto-installed via `requirements.txt`)
- **piper-tts** + **ffmpeg** — for text-to-speech replies
- A voice model for piper (e.g. `es_ES-davefx-medium`)

---

## Installation

```bash
git clone https://github.com/enriqueav99/claude-telegram-gateway.git claude-telegram-bot
cd claude-telegram-bot
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` with your token and user ID:

```env
TELEGRAM_BOT_TOKEN=12345678:AAHdqTcv...
ALLOWED_USERS=123456789
```

Start the bot:

```bash
bash start.sh
```

Logs go to `data/bot.log`. To tail them:

```bash
tail -f data/bot.log
```

### Auto-start on boot (no root required)

```bash
(crontab -l 2>/dev/null; echo "@reboot bash /path/to/claude-telegram-bot/start.sh") | crontab -
```

Or use the included watchdog to restart automatically if the bot crashes:

```bash
# Run watchdog every 5 minutes via cron
*/5 * * * * bash /path/to/claude-telegram-bot/watchdog.sh
```

### Auto-start with systemd (requires root)

A ready-made unit file is included at [`claude-telegram-bot.service`](claude-telegram-bot.service). Edit the `User=` line to match the Linux user that should run the bot, then:

```bash
sudo cp claude-telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now claude-telegram-bot
```

Logs go to `journalctl -u claude-telegram-bot -f` as well as `data/bot.log`.

---

## Configuration

All configuration is via `.env`. See [`.env.example`](.env.example) for a full reference.

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | ✅ | — | Token from @BotFather |
| `ALLOWED_USERS` | ✅ | — | Comma-separated Telegram user IDs |
| `LOG_LEVEL` | ☐ | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `WEBHOOK_PORT` | ☐ | `8765` | Port for the alert webhook server (0 to disable) |
| `DIGEST_TIME` | ☐ | `08:00` | HH:MM UTC for the daily cost/session digest |
| `COST_LIMIT_DAILY_USD` | ☐ | `0` | Daily spend cap in USD (0 = unlimited) |
| `SHARED_STATUS_FILE` | ☐ | — | Extra path to mirror `data/status.json` to, e.g. for an external dashboard |
| `CLAUDE_BOT_DIR` | ☐ | — | Overrides where `tg-notify`/`tg-send` look for this bot's `.env` |

---

## Commands

### Sessions

| Command | Description |
|---|---|
| `/new [name]` | Create a new session (auto-named if no name given) |
| `/sessions` | List all sessions with cost, model, and last-used date |
| `/switch <name>` | Switch the active session |
| `/del <name>` | Delete a session |
| `/cost` | Show per-session and daily spend |

### Per-session settings

| Command | Description |
|---|---|
| `/model [id]` | View or change the Claude model (full ID — see `/models` for the current list) |
| `/models` | List all available models from the Anthropic API |
| `/cd [path]` | View or change the working directory Claude runs in |
| `/prompt [text\|clear]` | View, set, or clear the system prompt for the active session |
| `/safe [on\|off]` | Toggle safe mode (read-only — no command execution) |

### Tasks & automation

| Command | Description |
|---|---|
| `/tarea <prompt>` | Run Claude in the background without blocking the chat (inherits the active session's safe-mode setting) |
| `/abort` | Cancel the current in-progress response |
| `/tareas` | Check if there is an active response running |
| `/cron add HH:MM <prompt>` | Schedule a daily prompt at a fixed UTC time |
| `/cron` | List scheduled prompts |
| `/cron del <id>` | Remove a scheduled prompt |

### Shortcuts

| Command | Description |
|---|---|
| `/atajo add <name> <prompt>` | Save a prompt shortcut |
| `/t <name> [extra text]` | Run a saved shortcut (optional extra appended) |
| `/atajo` | List all shortcuts |
| `/atajo del <name>` | Delete a shortcut |

### MCP Servers

| Command | Description |
|---|---|
| `/mcp` | List configured MCP servers |
| `/mcp add <name> <command> [args]` | Add an MCP server |
| `/mcp del <name>` | Remove an MCP server |

### Search & system

| Command | Description |
|---|---|
| `/find <text>` | Search the local response history |
| `/digest [HH:MM]` | View or change the daily digest time |
| `/restart` | Restart the bot process |
| `/help` | Show the full command reference |

---

## Voice

Send a voice note → the bot transcribes it with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) → forwards to Claude → reads the reply aloud with [piper-tts](https://github.com/rhasspy/piper).

Voice replies are sent as Telegram voice messages (OGG/Opus). Requires `ffmpeg` to be installed and a piper voice model downloaded.

> Voice features work out of the box if `faster-whisper` and `piper-tts` are installed. If you only want text chat, they are harmless to leave in `requirements.txt`.

---

## Webhook alerts

The bot can receive HTTP POST requests from external monitoring systems:

```
POST http://<your-server>:8765/alert
Content-Type: application/json

{"title": "Disk usage > 90%", "body": "Volume /data at 93%."}
```

Claude analyses the alert and sends a summary to all allowed users. This integrates with Grafana Alertmanager, Uptime Kuma, or any webhook-capable monitoring tool.

> **Security note:** the webhook endpoint has no authentication and listens on `0.0.0.0`. Alerts are always analysed in **safe mode** (no `--dangerously-skip-permissions`), so POSTed content can't make Claude run commands or modify files — but it's still forwarded into a prompt, so treat the endpoint as untrusted input (prompt injection risk) and don't expose `WEBHOOK_PORT` directly to the internet. Keep it on a private network/VPN, or put it behind a reverse proxy that adds auth (e.g. a shared-secret header checked by nginx) before it reaches the bot.

---

## `tg-notify` and `tg-send`

On startup the bot installs two shell scripts to `~/bin/`:

- **`tg-notify "message"`** — sends a text message to all allowed users
- **`tg-send <file> [caption]`** — uploads a file as a Telegram document

Claude can use these to push updates proactively:

```
You: Analyse the logs and notify me when you find the root cause
Claude: [works…]
Claude: tg-notify "Found it: OOM killer hit nginx at 03:42 UTC"
```

---

## Project layout

```
claude-telegram-bot/
├── bot.py                  # Entry point: startup, handler registration, shutdown
├── config.py               # BotConfig dataclass loaded from .env
├── start.sh                # PID-locked launcher
├── watchdog.sh             # Crash watchdog for cron
├── claude-telegram-bot.service  # Optional systemd unit
├── requirements.txt        # Python dependencies
├── requirements-dev.txt    # Test/lint dependencies (pytest, ruff)
├── pyproject.toml          # pytest config
├── handlers/
│   ├── auth.py             # @require_auth decorator
│   └── claude.py           # All Telegram command and message handlers
├── modules/
│   ├── claude_runner.py    # Subprocess wrapper for the claude CLI
│   ├── jsonstore.py        # Shared atomic JSON write helper
│   ├── session_store.py    # Session persistence (data/sessions.json)
│   ├── cron_store.py       # Scheduled prompt persistence
│   ├── history_store.py    # Searchable response history
│   ├── shortcut_store.py   # Prompt shortcuts
│   ├── mcp_store.py        # MCP server config (writes ~/.claude/settings.json)
│   ├── chat_queue.py       # Per-chat lock to serialise concurrent messages
│   ├── alert_server.py     # aiohttp webhook server for monitoring alerts
│   ├── transcriber.py      # Voice transcription via faster-whisper
│   ├── tts.py              # Text-to-speech via piper-tts
│   ├── models_api.py       # Anthropic models API wrapper
│   └── status_writer.py    # Writes status info for external monitoring
├── tools/
│   ├── tg-notify           # Shell script: send Telegram message
│   └── tg-send             # Shell script: send Telegram file
├── tests/                  # pytest suite (see Development below)
├── .github/workflows/ci.yml  # Lint + test on push/PR
└── data/                   # Runtime data (gitignored)
    ├── sessions.json
    ├── cron_prompts.json
    ├── history.json
    ├── shortcuts.json
    └── bot.pid / bot.log
```

---

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
pytest
```

Tests cover the pure logic (JSON stores, command assembly for the `claude` CLI, chat-queue locking/cancellation, formatting helpers) — they don't hit Telegram or spawn real `claude`/voice models. CI (`.github/workflows/ci.yml`) runs both on every push and PR to `main`.

---

## License

[Apache 2.0](LICENSE) — use it, fork it, ship it.

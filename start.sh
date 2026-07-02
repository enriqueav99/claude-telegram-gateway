#!/bin/bash
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

set -a
source "$SCRIPT_DIR/.env"
set +a

export HOME="$HOME"
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"

PID_FILE="$SCRIPT_DIR/data/bot.pid"
if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE")
    if kill -0 "$OLD_PID" 2>/dev/null; then
        echo "Bot ya corriendo con PID $OLD_PID. Usa: kill $OLD_PID"
        exit 1
    fi
fi

cd "$SCRIPT_DIR"
exec python3 bot.py >> "$SCRIPT_DIR/data/bot.log" 2>&1

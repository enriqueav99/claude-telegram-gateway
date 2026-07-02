#!/bin/bash
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PID_FILE="$SCRIPT_DIR/data/bot.pid"
LOG="$SCRIPT_DIR/data/bot.log"

if [ ! -f "$PID_FILE" ]; then
    echo "$(date -Iseconds) [watchdog] Sin PID file, relanzando bot" >> "$LOG"
    bash "$SCRIPT_DIR/start.sh" &
    exit 0
fi

PID=$(cat "$PID_FILE")
if ! kill -0 "$PID" 2>/dev/null; then
    echo "$(date -Iseconds) [watchdog] Bot caído (PID $PID), relanzando" >> "$LOG"
    rm -f "$PID_FILE"
    bash "$SCRIPT_DIR/start.sh" &
fi

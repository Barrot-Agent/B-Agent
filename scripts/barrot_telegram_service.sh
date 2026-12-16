#!/usr/bin/env bash
# Manage the Barrot Telegram bridge as a background process.
#
#   scripts/barrot_telegram_service.sh start|stop|restart|status|logs|run
#
# State lives outside the checkout when BARROT_TELEGRAM_PID is set. The
# configuration preflight runs before any process is spawned, so a missing
# token or chat id fails here instead of looping in the background.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="${BARROT_TELEGRAM_PID:-$ROOT/data/telegram/bridge.pid}"
LOG_FILE="${BARROT_TELEGRAM_SERVICE_LOG:-$ROOT/data/telegram/bridge.log}"
PYTHON="${PYTHON:-python3}"

running() {
  [[ -f "$PID_FILE" ]] || return 1
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  [[ -n "$pid" ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

start() {
  if running; then
    echo "already running (pid $(cat "$PID_FILE"))"
    return 0
  fi

  mkdir -p "$(dirname "$PID_FILE")" "$(dirname "$LOG_FILE")"

  if ! (cd "$ROOT" && "$PYTHON" -m barrot_agent.telegram --check); then
    echo "configuration check failed; not started" >&2
    return 2
  fi

  (
    cd "$ROOT"
    nohup "$PYTHON" -m barrot_agent.telegram >>"$LOG_FILE" 2>&1 &
    echo $! >"$PID_FILE"
  )

  sleep 1
  if running; then
    echo "started (pid $(cat "$PID_FILE"), log $LOG_FILE)"
    return 0
  fi

  echo "failed to start; last log lines:" >&2
  tail -n 20 "$LOG_FILE" >&2 || true
  rm -f "$PID_FILE"
  return 1
}

stop() {
  if ! running; then
    rm -f "$PID_FILE"
    echo "stopped"
    return 0
  fi

  local pid
  pid="$(cat "$PID_FILE")"
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.5
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
  echo "stopped (pid $pid)"
}

status() {
  if running; then
    echo "running (pid $(cat "$PID_FILE"))"
    return 0
  fi
  echo "stopped"
  return 1
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) status ;;
  logs) touch "$LOG_FILE"; exec tail -n "${2:-50}" -f "$LOG_FILE" ;;
  run) cd "$ROOT"; exec "$PYTHON" -m barrot_agent.telegram ;;
  *)
    echo "usage: $0 {start|stop|restart|status|logs|run}" >&2
    exit 2
    ;;
esac

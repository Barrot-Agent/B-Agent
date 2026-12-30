#!/data/data/com.termux/files/usr/bin/sh
REPO="$HOME/barrot/B-Agent-repair-20261125-113820"
LOG="$HOME/.barrot_logs/overnight_loop.log"
cd "$REPO" || exit 1

while true; do
  echo "=== Overnight Cycle $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" >> "$LOG"
  [ -x scripts/termux_discovery_sync.sh ] && bash scripts/termux_discovery_sync.sh >> "$LOG" 2>&1
  [ -x scripts/autonomous_promote_and_bundle.py ] && python3 scripts/autonomous_promote_and_bundle.py >> "$LOG" 2>&1
  sleep 1800
done

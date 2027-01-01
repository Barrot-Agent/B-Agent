#!/data/data/com.termux/files/usr/bin/sh
REPO="$HOME/barrot/B-Agent-repair-20261125-113820"
LOG="$HOME/.barrot_logs/overnight_loop.log"
cd "$REPO" || exit 1

while true; do
  echo "=== Overnight Cycle $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" >> "$LOG"
  [ -x scripts/termux_discovery_sync.sh ] && bash scripts/termux_discovery_sync.sh >> "$LOG" 2>&1
  [ -x scripts/autonomous_promote_and_bundle.py ] && python3 scripts/autonomous_promote_and_bundle.py >> "$LOG" 2>&1
  if [ "${BARROT_BATCH_ASK_ENABLED:-1}" = "1" ] && [ -f "scripts/barrot_batch_ask.py" ] && [ -f "brain_corpus/live_arxiv_frontier.json" ]; then
    python3 scripts/barrot_batch_ask.py \
      --input-json brain_corpus/live_arxiv_frontier.json \
      --instruction "Generate 1 falsifiable conjecture per preprint mapped to live_repo_tree.json." \
      --out brain_corpus/batch_ask_synthesis.json >> "$LOG" 2>&1 || true
  fi
  sleep 1800
done

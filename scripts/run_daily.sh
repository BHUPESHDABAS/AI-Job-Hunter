#!/bin/zsh
# Daily job run (used by the launchd schedule). Logs to data/daily.log
cd "$(dirname "$0")/.." || exit 1
echo "===== $(date) =====" >> data/daily.log
.venv/bin/python -m jobhunter run >> data/daily.log 2>&1

#!/usr/bin/env bash
# Run the domain evaluation once and archive the scorecard.
#
# Usage: scripts/eval_history.sh        (called by the daily reliability cron
# or by hand). Scorecards accumulate under the ignored .runtime/eval-history/
# so model reliability can be tracked across days and model changes.
set -uo pipefail
cd "$(dirname "$0")/.."

mkdir -p .runtime/eval-history
STAMP=$(date +%Y%m%dT%H%M%S)
MODEL=$(grep '^BIOMNI_LLM_MODEL=' .env 2>/dev/null | cut -d= -f2- || true)
MODEL=${MODEL:-unknown}
LOG=".runtime/eval-history/${STAMP}-${MODEL}.log"

{
    echo "# model=${MODEL} date=$(date --iso-8601=seconds)"
    python3 scripts/eval_domain.py --runs 1
} | tee "$LOG"

EXIT=${PIPESTATUS[1]}
echo "scorecard archived: $LOG"
exit "$EXIT"

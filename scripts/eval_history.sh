#!/usr/bin/env bash
# Run the domain evaluation once and archive both log and JSON scorecard.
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
SAFE_MODEL=$(printf '%s' "$MODEL" | tr '/: ' '---')
BASE=".runtime/eval-history/${STAMP}-${SAFE_MODEL}"
LOG="${BASE}.log"
JSON_OUT="${BASE}.json"

PREV_JSON=$(ls -1t .runtime/eval-history/*.json 2>/dev/null | head -n 1 || true)
HAS_BASELINE=0
for arg in "$@"; do
    case "$arg" in
        --baseline|--baseline=*) HAS_BASELINE=1 ;;
    esac
done

EXTRA_ARGS=()
if [ "$HAS_BASELINE" -eq 0 ] && [ -n "$PREV_JSON" ] && [ -f "$PREV_JSON" ]; then
    EXTRA_ARGS+=(--baseline "$PREV_JSON")
fi

{
    echo "# model=${MODEL} date=$(date --iso-8601=seconds) json=${JSON_OUT}"
    python3 scripts/eval_domain.py --runs 1 --json-out "$JSON_OUT" "${EXTRA_ARGS[@]}" "$@"
} | tee "$LOG"

EXIT=${PIPESTATUS[0]}
echo "scorecard archived: $LOG"
if [ -f "$JSON_OUT" ]; then
    echo "json scorecard archived: $JSON_OUT"
fi
exit "$EXIT"

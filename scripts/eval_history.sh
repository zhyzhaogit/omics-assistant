#!/usr/bin/env bash
# Run the domain evaluation once and archive both log and JSON scorecard.
#
# Usage: scripts/eval_history.sh        (called by the daily reliability cron
# or by hand). Scorecards accumulate under the ignored .runtime/eval-history/
# so model reliability can be tracked across days and model changes.
set -uo pipefail
cd "$(dirname "$0")/.."

umask 077
HISTORY=.runtime/eval-history
STAMP=$(date +%Y%m%dT%H%M%S)
MODEL=$(grep '^BIOMNI_LLM_MODEL=' .env 2>/dev/null | cut -d= -f2- || true)
MODEL=${MODEL:-unknown}
SAFE_MODEL=$(printf '%s' "$MODEL" | tr '/: ' '---')
HAS_BASELINE=0
for arg in "$@"; do
    case "$arg" in
        --baseline|--baseline=*) HAS_BASELINE=1 ;;
        # Filtered and best-of-N scores must never become the daily baseline.
        --task|--task=*|--category|--category=*|--runs|--runs=*|--selftest) HISTORY=.runtime/eval-history/partial ;;
    esac
done

mkdir -p "$HISTORY" || exit 2
LOG=$(mktemp "$HISTORY/${STAMP}-${SAFE_MODEL}-XXXXXXXX.log") || exit 2
JSON_OUT="${LOG%.log}.json"
EXTRA_ARGS=()
if [[ "$HISTORY" == .runtime/eval-history && "$HAS_BASELINE" == 0 ]]; then
    PREV_JSON=$(ls -1t "$HISTORY"/*.json 2>/dev/null | head -n 1 || true)
    if [[ -n "$PREV_JSON" ]]; then
        EXTRA_ARGS+=(--baseline "$PREV_JSON")
    fi
fi

{
    echo "# model=${MODEL} date=$(date --iso-8601=seconds) json=${JSON_OUT}"
    python3 scripts/eval_domain.py --runs 1 --json-out "$JSON_OUT" "${EXTRA_ARGS[@]}" "$@"
} | tee "$LOG"

EXIT=${PIPESTATUS[0]}
echo "evaluation log: $LOG"
if [[ -s "$JSON_OUT" ]]; then
    echo "json scorecard archived: $JSON_OUT"
fi
exit "$EXIT"

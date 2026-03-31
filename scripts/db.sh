#!/bin/bash
# db.sh — Database operations wrapper for NERV
#
# Drop-in replacement for Supabase-specific update_supabase.sh
# Delegates to db.py, which supports both SQLite and Supabase.
#
# Usage:
#   bash db.sh log-new <task_id> <agent> <title> <input_summary> <next_step>
#   bash db.sh log-update <task_id> <status> [output] [--skip-review]
#   bash db.sh log-review-increment <task_id> [output]
#   bash db.sh review-start <review_task_id>
#   bash db.sh review-pass <review_task_id> [output]
#   bash db.sh review-close <review_task_id> [output]
#   bash db.sh <agent_id> <idle|busy|running|alert|offline> [last_task]
#
# Environment:
#   NERV_DB_PATH       — SQLite path (default: ./nerv.db)
#   SUPABASE_URL       — If set, use Supabase instead of SQLite
#   SUPABASE_ANON_KEY  — Required when using Supabase

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-python3}"
DB_PY="${SCRIPT_DIR}/db.py"

case "${1:-}" in

  log-new)
    # log-new <task_id> <agent> <title> <input_summary> <next_step>
    $PYTHON "$DB_PY" task new "${2:-}" "${3:-}" "${4:-}" "${5:-}" "${6:-tyg}"
    ;;

  log-update)
    # log-update <task_id> <status> [output] [--skip-review]
    TASK_ID="${2:-}"
    STATUS="${3:-}"
    OUTPUT="${4:-}"
    EXTRA_ARGS=()
    for arg in "${@:5}"; do
      [[ "$arg" == "--skip-review" ]] && EXTRA_ARGS+=("--skip-review")
    done
    $PYTHON "$DB_PY" task update "$TASK_ID" "$STATUS" "$OUTPUT" "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"
    ;;

  log-review-increment)
    # log-review-increment <task_id> [output]
    $PYTHON "$DB_PY" task review-increment "${2:-}" "${3:-}"
    ;;

  review-start)
    REVIEW_TASK_ID="${2:-}"
    if [[ "$REVIEW_TASK_ID" != review_* ]]; then
      echo "❌ review-start: task_id must start with 'review_' (got: '$REVIEW_TASK_ID')"
      exit 1
    fi
    bash "$0" log-update "$REVIEW_TASK_ID" running ""
    ;;

  review-pass)
    REVIEW_TASK_ID="${2:-}"
    CONCLUSION="${3:-}"
    if [[ "$REVIEW_TASK_ID" != review_* ]]; then
      echo "❌ review-pass: task_id must start with 'review_' (got: '$REVIEW_TASK_ID')"
      exit 1
    fi
    bash "$0" log-update "$REVIEW_TASK_ID" done "$CONCLUSION" --skip-review
    ;;

  review-close)
    REVIEW_TASK_ID="${2:-}"
    CONCLUSION="${3:-}"
    if [[ "$REVIEW_TASK_ID" != review_* ]]; then
      echo "❌ review-close: task_id must start with 'review_' (got: '$REVIEW_TASK_ID')"
      exit 1
    fi
    bash "$0" log-update "$REVIEW_TASK_ID" done "$CONCLUSION" --skip-review
    ;;

  log-task)
    # log-task <task_id> <agent> <status> <title> <input> <output>
    $PYTHON "$DB_PY" task new "${2:-}" "${3:-}" "${5:-}" "${6:-}" tyg
    $PYTHON "$DB_PY" task update "${2:-}" "${4:-}" "${7:-}" --skip-review
    ;;

  *)
    # agent status update: db.sh <agent_id> <status> [last_task]
    AGENT_ID="${1:-tyg}"
    # normalize case
    AGENT_ID=$(echo "$AGENT_ID" | tr '[:upper:]' '[:lower:]')
    STATUS="${2:-idle}"
    LAST_TASK="${3:-}"
    $PYTHON "$DB_PY" agent update "$AGENT_ID" "$STATUS" "$LAST_TASK"
    ;;

esac

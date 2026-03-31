#!/bin/bash
# dispatch_task.sh — Standard task dispatch script
#
# Usage:
#   bash dispatch_task.sh <agent> <task_id> <title> <input_summary> <next_step> <message>
#   bash dispatch_task.sh cancel <task_id> [reason]
#
# Arguments (dispatch mode):
#   agent         — Target agent (kira/asuka/rei/l/gojo)
#   task_id       — Task ID (e.g., task_xxx_20260101_1)
#   title         — Short task title
#   input_summary — Task input description
#   next_step     — Next step after completion (agent name or "tyg")
#   message       — Full task instruction to send the agent
#
# Environment variables:
#   GATEWAY_URL         — OpenClaw gateway URL (default: http://localhost:18789)
#   GATEWAY_TOKEN       — OpenClaw gateway token
#   NERV_DB_PATH        — SQLite DB path (default: ./nerv.db)
#   SUPABASE_URL        — Supabase project URL (optional, enables Supabase backend)
#   SUPABASE_ANON_KEY   — Supabase anon key (optional)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# ─── db.py helpers ───────────────────────────────────────────
# All data access goes through db.py — works with both SQLite and Supabase
_db() {
  python3 "${SCRIPT_DIR}/db.py" "$@"
}

# ──────────────────────────────────────────────
# Cancel mode: bash dispatch_task.sh cancel <task_id> [reason]
# ──────────────────────────────────────────────
if [ "$1" = "cancel" ]; then
  CANCEL_TASK_ID="$2"
  CANCEL_REASON="${3:-cancelled by orchestrator}"

  if [ -z "$CANCEL_TASK_ID" ]; then
    echo "❌ Usage: bash dispatch_task.sh cancel <task_id> [reason]"
    exit 1
  fi

  echo "=========================================="
  echo "🚫 Cancelling task: $CANCEL_TASK_ID"
  echo "   Reason: $CANCEL_REASON"
  echo "=========================================="

  # Check current task status via db.py
  TASK_JSON=$(_db task get "$CANCEL_TASK_ID" 2>/dev/null || echo "{}")
  TASK_STATUS=$(echo "$TASK_JSON" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('status',''))" 2>/dev/null)
  TASK_AGENT=$(echo "$TASK_JSON" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('assigned_to',''))" 2>/dev/null)

  if [ -z "$TASK_STATUS" ]; then
    echo "❌ Task not found: $CANCEL_TASK_ID"
    exit 1
  fi

  echo "   Current status: $TASK_STATUS  assigned_to: $TASK_AGENT"

  # Terminal states — nothing to cancel
  if [ "$TASK_STATUS" = "done" ] || [ "$TASK_STATUS" = "qafailed" ] || [ "$TASK_STATUS" = "cancelled" ]; then
    echo "⚠️  Task already in terminal state ($TASK_STATUS), nothing to cancel"
    exit 0
  fi

  # Mark as cancelled via db.py
  _db task update "$CANCEL_TASK_ID" cancelled "$CANCEL_REASON"
  echo "✅ task updated → cancelled"

  # Notify agent if it was active
  if [ "$TASK_STATUS" = "running" ] || [ "$TASK_STATUS" = "waiting" ]; then
    if [ -n "$TASK_AGENT" ] && [ "$TASK_AGENT" != "null" ]; then
      openclaw agent --agent "$TASK_AGENT" \
        --message "【Task Cancelled】task_id: $CANCEL_TASK_ID has been cancelled. Reason: $CANCEL_REASON. If you are executing this task, stop immediately. Do not submit for review. Call \`python3 agent_workflow.py idle ${TASK_AGENT}\` to clear your status." \
        --timeout 10 2>/dev/null || echo "⚠️  Notify timed out (agent may be idle)"
    fi
  fi

  echo "✅ Task $CANCEL_TASK_ID cancelled"
  exit 0
fi

# ──────────────────────────────────────────────
# Dispatch mode
# ──────────────────────────────────────────────
AGENT=$1
TASK_ID=$2
TITLE=$3
INPUT_SUMMARY=$4
NEXT_STEP=$5
MESSAGE=$6

# Validate required args
if [ -z "$AGENT" ] || [ -z "$TASK_ID" ] || [ -z "$TITLE" ] || [ -z "$MESSAGE" ]; then
  echo "❌ Usage: bash dispatch_task.sh <agent> <task_id> <title> <input_summary> <next_step> <message>"
  exit 1
fi

# Validate next_step
case "$NEXT_STEP" in
  rei|kira|asuka|l|tyg|gojo) ;;
  *)
    echo "❌ Invalid next_step: \"$NEXT_STEP\""
    echo "   Must be one of: rei / kira / asuka / l / tyg / gojo"
    exit 1
    ;;
esac

echo "=========================================="
echo "📋 Dispatching: $TASK_ID → $AGENT"
echo "   Title: $TITLE"
echo "   Next step: $NEXT_STEP"
echo "=========================================="

# Step 1: Check if task already exists
EXISTING_STATUS=$(_db task get "$TASK_ID" 2>/dev/null | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('status',''))" 2>/dev/null || echo "")

if [ -n "$EXISTING_STATUS" ]; then
  echo "⚠️  Task $TASK_ID already exists, status: $EXISTING_STATUS"
  if [ "$EXISTING_STATUS" = "done" ] || [ "$EXISTING_STATUS" = "qafailed" ]; then
    echo "❌ Task already in terminal state — cannot re-dispatch"
    exit 1
  fi
  echo "   Already exists (non-terminal), skipping registration"
else
  # Step 2: Register task
  bash "${SCRIPT_DIR}/db.sh" log-new "$TASK_ID" "$AGENT" "$TITLE" "$INPUT_SUMMARY" "$NEXT_STEP"
  echo "✅ Task registered: $TASK_ID → $AGENT [waiting]"
fi

# Step 3: Check agent status via db.py
AGENT_JSON=$(_db agent get "$AGENT" 2>/dev/null || echo "{}")
CURRENT_STATUS=$(echo "$AGENT_JSON" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('status','unknown'))" 2>/dev/null || echo "unknown")
echo "   Agent status: $CURRENT_STATUS"

# Step 4: Append standard footer to task message
STANDARD_FOOTER="

---
⚠️ Execution rules:
- Keep each turn under 15 minutes
- Write intermediate results to a file after each key step
- If aborted mid-task, read intermediate files on retry instead of starting over

⚠️ Completion rule (non-negotiable):
- Call \`python3 agent_workflow.py done\` on completion (goes through QA review)
- ❌ Do NOT use \`agent_workflow.py skip\` unless explicitly authorized in this instruction
- next_step is locked to: $NEXT_STEP (do not modify)
"

FULL_MESSAGE="${MESSAGE}${STANDARD_FOOTER}"

# Step 5: Dispatch or queue
if [ "$CURRENT_STATUS" = "busy" ]; then
  echo "⏸️  Agent $AGENT is busy — task queued as waiting. Will auto-pick up when current task completes."
else
  TMP_MSG=$(mktemp)
  echo "$FULL_MESSAGE" > "$TMP_MSG"
  openclaw agent --agent "$AGENT" --message "$(cat "$TMP_MSG")" --timeout 30
  SEND_EXIT=$?
  rm -f "$TMP_MSG"
  if [ $SEND_EXIT -eq 0 ]; then
    echo "✅ Message sent: $TASK_ID → $AGENT"
  else
    echo "⚠️  openclaw agent returned $SEND_EXIT — message may have arrived but timed out"
  fi
fi

echo "=========================================="
echo "✅ dispatch_task.sh done"

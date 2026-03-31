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
# Environment variables required:
#   SUPABASE_URL        — Your Supabase project URL
#   SUPABASE_ANON_KEY   — Your Supabase anon key
#   GATEWAY_URL         — OpenClaw gateway URL (default: http://localhost:18789)
#   GATEWAY_TOKEN       — OpenClaw gateway token

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ANON_KEY="${SUPABASE_ANON_KEY:?'SUPABASE_ANON_KEY not set'}"
SUPABASE_URL="${SUPABASE_URL:?'SUPABASE_URL not set'}"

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

  # Check current task status
  TASK_ROW=$(curl -s \
    -H "apikey: ${ANON_KEY}" \
    -H "Authorization: Bearer ${ANON_KEY}" \
    "${SUPABASE_URL}/rest/v1/task_logs?task_id=eq.${CANCEL_TASK_ID}&select=task_id,status,assigned_to")

  if ! echo "$TASK_ROW" | grep -q "\"task_id\""; then
    echo "❌ Task not found: $CANCEL_TASK_ID"
    exit 1
  fi

  TASK_STATUS=$(echo "$TASK_ROW" | python3 -c "import sys,json; rows=json.loads(sys.stdin.read()); print(rows[0]['status'])" 2>/dev/null)
  TASK_AGENT=$(echo "$TASK_ROW" | python3 -c "import sys,json; rows=json.loads(sys.stdin.read()); print(rows[0]['assigned_to'])" 2>/dev/null)

  echo "   Current status: $TASK_STATUS  assigned_to: $TASK_AGENT"

  # Terminal states — nothing to cancel
  if [ "$TASK_STATUS" = "done" ] || [ "$TASK_STATUS" = "qafailed" ] || [ "$TASK_STATUS" = "cancelled" ]; then
    echo "⚠️  Task already in terminal state ($TASK_STATUS), nothing to cancel"
    exit 0
  fi

  # Mark as cancelled
  HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" -X PATCH \
    -H "apikey: ${ANON_KEY}" \
    -H "Authorization: Bearer ${ANON_KEY}" \
    -H "Content-Type: application/json" \
    -d "{\"status\":\"cancelled\",\"output\":\"$CANCEL_REASON\",\"updated_at\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" \
    "${SUPABASE_URL}/rest/v1/task_logs?task_id=eq.${CANCEL_TASK_ID}")

  [ "$HTTP_CODE" = "204" ] && echo "✅ task_logs updated → cancelled" || echo "⚠️  PATCH returned $HTTP_CODE"

  # Notify agent if running/waiting
  if [ "$TASK_STATUS" = "running" ] || [ "$TASK_STATUS" = "waiting" ]; then
    if [ -n "$TASK_AGENT" ] && [ "$TASK_AGENT" != "null" ]; then
      openclaw agent --agent "$TASK_AGENT" \
        --message "【Task Cancelled】task_id: $CANCEL_TASK_ID has been cancelled. Reason: $CANCEL_REASON. If you are executing this task, stop immediately. Do not submit for review. Call update_supabase.sh ${TASK_AGENT} idle 'task cancelled'." \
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
EXISTING=$(curl -s \
  -H "apikey: ${ANON_KEY}" \
  -H "Authorization: Bearer ${ANON_KEY}" \
  "${SUPABASE_URL}/rest/v1/task_logs?task_id=eq.${TASK_ID}&select=task_id,status")

if echo "$EXISTING" | grep -q "\"task_id\""; then
  STATUS=$(echo "$EXISTING" | grep -o '"status":"[^"]*"' | head -1 | cut -d'"' -f4)
  echo "⚠️  Task $TASK_ID already exists, status: $STATUS"
  if [ "$STATUS" = "done" ] || [ "$STATUS" = "qafailed" ]; then
    echo "❌ Task already in terminal state — cannot re-dispatch"
    exit 1
  fi
  echo "   Already exists (non-terminal), skipping registration"
else
  # Step 2: Register task
  bash "${SCRIPT_DIR}/update_supabase.sh" log-new "$TASK_ID" "$AGENT" "$TITLE" "$INPUT_SUMMARY" "$NEXT_STEP"
  echo "✅ Task registered: $TASK_ID → $AGENT [waiting]"
fi

# Step 3: Check agent status
AGENT_STATUS=$(curl -s \
  -H "apikey: ${ANON_KEY}" \
  -H "Authorization: Bearer ${ANON_KEY}" \
  "${SUPABASE_URL}/rest/v1/agent_status?id=eq.${AGENT}&select=status")
CURRENT_STATUS=$(echo "$AGENT_STATUS" | grep -o '"status":"[^"]*"' | head -1 | cut -d'"' -f4)
echo "   Agent status: ${CURRENT_STATUS:-unknown}"

# Step 4: Append standard footer to task message
STANDARD_FOOTER="

---
⚠️ Execution rules:
- Keep each turn under 15 minutes
- Write intermediate results to a file after each key step: ./results/${TASK_ID}_stepN.md
- If aborted mid-task, read intermediate files on retry instead of starting over

⚠️ Completion rule (non-negotiable):
- Call \`agent_workflow.py done\` on completion (goes through QA review)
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
  openclaw agent --agent "$AGENT" --message "$(cat $TMP_MSG)" --timeout 30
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

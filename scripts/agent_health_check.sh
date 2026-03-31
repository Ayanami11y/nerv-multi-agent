#!/bin/bash
# agent_health_check.sh — Agent health monitoring with auto-redispatch
#
# Three-tier thresholds: warn / ask / declare dead
#
# Usage:
#   bash agent_health_check.sh                  # Check all agents
#   bash agent_health_check.sh rei              # Check specific agent
#   bash agent_health_check.sh --dry-run        # Dry run (no writes, no alerts)
#   bash agent_health_check.sh rei --dry-run    # Combined
#
# Environment variables required:
#   SUPABASE_URL        — Your Supabase project URL
#   SUPABASE_ANON_KEY   — Your Supabase anon key
#   GATEWAY_URL         — OpenClaw gateway URL
#   GATEWAY_TOKEN       — OpenClaw gateway token
#   NOTIFY_TARGET       — IM user/channel to send alerts to
#   SESSION_BASE_DIR    — Base directory containing agent session files
#                         Expected structure: $SESSION_BASE_DIR/<agent>/sessions/*.jsonl

set -uo pipefail

# ============================================================
# Configuration
# ============================================================
WARN_MINUTES=10     # ⚠️  Warn: send alert, no data changes
ASK_MINUTES=15      # 🔍 Ask: send alert + ask the agent "are you there?"
DEAD_MINUTES=30     # 🔴 Dead: mark offline + blocked + auto-redispatch

MAX_AUTO_RETRY=2    # Max auto-redispatch attempts before escalating to human
RETRY_DIR="${RETRY_DIR:-/tmp/nerv_retry_records}"  # Retry count storage

SUPABASE_URL="${SUPABASE_URL:?'SUPABASE_URL not set'}"
SUPABASE_ANON_KEY="${SUPABASE_ANON_KEY:?'SUPABASE_ANON_KEY not set'}"
GATEWAY_URL="${GATEWAY_URL:-http://localhost:18789}"
GATEWAY_TOKEN="${GATEWAY_TOKEN:?'GATEWAY_TOKEN not set'}"
NOTIFY_TARGET="${NOTIFY_TARGET:?'NOTIFY_TARGET not set'}"
SESSION_BASE_DIR="${SESSION_BASE_DIR:?'SESSION_BASE_DIR not set'}"

# Agent names to monitor
ALL_AGENTS=(kira asuka rei l gojo)

# ============================================================
# Argument parsing
# ============================================================
DRY_RUN=false
TARGET_AGENT=""

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=true ;;
    -*)        echo "Unknown flag: $arg"; exit 1 ;;
    *)         TARGET_AGENT="$arg" ;;
  esac
done

AGENTS=("${ALL_AGENTS[@]}")
[ -n "$TARGET_AGENT" ] && AGENTS=("$TARGET_AGENT")

$DRY_RUN && echo "🧪 [DRY-RUN] Preview mode — no writes, no alerts" && echo ""

NOW=$(date +%s)
COUNT_HEALTHY=0; COUNT_WARN=0; COUNT_ASK=0; COUNT_DEAD=0; COUNT_SKIP=0

# ============================================================
# Helper functions
# ============================================================

get_agent_status() {
  curl -s \
    -H "apikey: ${SUPABASE_ANON_KEY}" \
    -H "Authorization: Bearer ${SUPABASE_ANON_KEY}" \
    "${SUPABASE_URL}/rest/v1/agent_status?id=eq.${1}&select=status&limit=1" \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print(d[0]['status'] if d else 'unknown')" 2>/dev/null \
    || echo "unknown"
}

get_running_tasks() {
  curl -s \
    -H "apikey: ${SUPABASE_ANON_KEY}" \
    -H "Authorization: Bearer ${SUPABASE_ANON_KEY}" \
    "${SUPABASE_URL}/rest/v1/task_logs?status=eq.running&assigned_to=ilike.${1}&select=task_id,title" \
    | python3 -c "
import json, sys
for t in json.load(sys.stdin):
    print(t['task_id'] + ':' + t.get('title','(no title)'))
" 2>/dev/null || true
}

get_latest_session_mtime() {
  local dir="${SESSION_BASE_DIR}/${1}/sessions"
  [ ! -d "$dir" ] && echo "0" && return
  local latest
  latest=$(ls -t "${dir}"/*.jsonl 2>/dev/null | head -1)
  [ -z "$latest" ] && echo "0" && return
  stat -c %Y "$latest" 2>/dev/null || echo "0"
}

patch_agent_offline() {
  local updated_at
  updated_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
  curl -s -X PATCH \
    -H "apikey: ${SUPABASE_ANON_KEY}" \
    -H "Authorization: Bearer ${SUPABASE_ANON_KEY}" \
    -H "Content-Type: application/json" \
    -H "Prefer: return=minimal" \
    "${SUPABASE_URL}/rest/v1/agent_status?id=eq.${1}" \
    -d "{\"status\":\"offline\",\"last_task\":\"[crashed] health check\",\"updated_at\":\"${updated_at}\"}" \
    -w "%{http_code}" -o /dev/null
}

patch_task_blocked() {
  local task_id=$1
  local note="${2:-Agent crashed — health check auto-marked}"
  curl -s -X PATCH \
    -H "apikey: ${SUPABASE_ANON_KEY}" \
    -H "Authorization: Bearer ${SUPABASE_ANON_KEY}" \
    -H "Content-Type: application/json" \
    -H "Prefer: return=minimal" \
    "${SUPABASE_URL}/rest/v1/task_logs?task_id=eq.${task_id}" \
    -d "{\"status\":\"blocked\",\"output_summary\":\"${note}\",\"updated_at\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" \
    -w "%{http_code}" -o /dev/null
}

patch_task_waiting() {
  curl -s -X PATCH \
    -H "apikey: ${SUPABASE_ANON_KEY}" \
    -H "Authorization: Bearer ${SUPABASE_ANON_KEY}" \
    -H "Content-Type: application/json" \
    -H "Prefer: return=minimal" \
    "${SUPABASE_URL}/rest/v1/task_logs?task_id=eq.${1}" \
    -d "{\"status\":\"waiting\",\"output_summary\":\"${2}\",\"updated_at\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" \
    -w "%{http_code}" -o /dev/null
}

get_retry_count() {
  local file="${RETRY_DIR}/${1}.retry"
  [ -f "$file" ] && cat "$file" 2>/dev/null || echo "0"
}

increment_retry_count() {
  local task_id=$1
  mkdir -p "$RETRY_DIR"
  local count
  count=$(get_retry_count "$task_id")
  echo $((count + 1)) > "${RETRY_DIR}/${task_id}.retry"
  date +%s > "${RETRY_DIR}/${task_id}.last_dispatch"
  echo $((count + 1))
}

REDISPATCH_COOLDOWN_MINUTES=20
is_redispatch_cooled_down() {
  local ts_file="${RETRY_DIR}/${1}.last_dispatch"
  [ ! -f "$ts_file" ] && echo "yes" && return
  local last_ts diff_min
  last_ts=$(cat "$ts_file" 2>/dev/null || echo "0")
  diff_min=$(( ($(date +%s) - last_ts) / 60 ))
  [ "$diff_min" -ge "$REDISPATCH_COOLDOWN_MINUTES" ] && echo "yes" || echo "no:${diff_min}min"
}

get_task_info() {
  curl -s \
    -H "apikey: ${SUPABASE_ANON_KEY}" \
    -H "Authorization: Bearer ${SUPABASE_ANON_KEY}" \
    "${SUPABASE_URL}/rest/v1/task_logs?task_id=eq.${1}&select=assigned_to,title,input_summary,next_step&limit=1" \
    2>/dev/null
}

auto_redispatch() {
  local task_id=$1
  local retry_num=$2
  local info
  info=$(get_task_info "$task_id")

  local agent title input next_step
  agent=$(echo "$info" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d[0].get('assigned_to','') if d else '')" 2>/dev/null)
  title=$(echo "$info" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d[0].get('title','') if d else '')" 2>/dev/null)
  input=$(echo "$info" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d[0].get('input_summary','') if d else '')" 2>/dev/null)
  next_step=$(echo "$info" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d[0].get('next_step','') if d else '')" 2>/dev/null)

  [ -z "$agent" ] || [ -z "$title" ] && echo "  ⚠️  Cannot get task info, skipping auto-redispatch" && return 1

  echo "  🔄 Auto-redispatch (reset in place): ${task_id} attempt #${retry_num} → ${agent}"

  # Force new session
  openclaw agent --agent "$agent" --message "/new" --timeout 15 > /dev/null 2>&1
  sleep 3

  # Reset task to waiting
  local note="[Auto-redispatch #${retry_num}] $(date '+%H:%M:%S') reset after provider abort"
  patch_task_waiting "$task_id" "$note"

  # Re-send task
  local msg="【Auto-redispatch #${retry_num}】task_id: ${task_id}

Previous execution was interrupted (provider abort). Please check for intermediate result files:
./results/${task_id}_step*.md (if any)

Task title: ${title}
Task description: ${input}

Please re-execute and call agent_workflow.py done when complete (next_step=${next_step})."

  openclaw agent --agent "$agent" --message "$msg" --timeout 30 > /dev/null 2>&1 || true
}

send_alert() {
  curl -s -X POST "${GATEWAY_URL}/tools/invoke" \
    -H "Authorization: Bearer ${GATEWAY_TOKEN}" \
    -H "Content-Type: application/json" \
    -d "{
      \"tool\": \"message\",
      \"args\": {
        \"action\": \"send\",
        \"target\": \"${NOTIFY_TARGET}\",
        \"message\": $(echo "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')
      }
    }" > /dev/null 2>&1
}

ask_agent() {
  local agent=$1
  local idle_min=$2
  (
    reply=$(timeout 180 openclaw agent --agent "${agent}" \
      --message "Are you there? Health check detected ${idle_min} minutes of silence. Please reply with your current status." 2>&1)
    if [ $? -eq 0 ] && [ -n "$reply" ]; then
      send_alert "🔍 [Reply] ${agent}: ${reply}"
    else
      send_alert "🔍 [No reply] ${agent} did not respond within 180s (silent ${idle_min}min)"
    fi
  ) &
}

# ============================================================
# Main detection loop
# ============================================================
echo "🔍 Health check started $(date '+%Y-%m-%d %H:%M:%S')"
echo "   Thresholds: warn=${WARN_MINUTES}min / ask=${ASK_MINUTES}min / dead=${DEAD_MINUTES}min"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

for agent in "${AGENTS[@]}"; do
  echo ""
  echo "▶ Checking [${agent}]"

  STATUS=$(get_agent_status "$agent")
  echo "  DB status: ${STATUS}"

  if [ "$STATUS" != "busy" ]; then
    echo "  ✅ Not busy (${STATUS}) — skip"
    COUNT_HEALTHY=$((COUNT_HEALTHY + 1))
    continue
  fi

  RUNNING_TASKS=$(get_running_tasks "$agent")
  if [ -z "$RUNNING_TASKS" ]; then
    echo "  ℹ️  Busy but no running tasks (may have just completed)"
    COUNT_SKIP=$((COUNT_SKIP + 1))
    continue
  fi

  echo "  Running tasks:"
  while IFS= read -r t; do echo "    - ${t}"; done <<< "$RUNNING_TASKS"

  MTIME=$(get_latest_session_mtime "$agent")
  if [ "$MTIME" = "0" ]; then
    echo "  ⚠️  No session files found"
    IDLE_MINUTES=999
  else
    IDLE_MINUTES=$(( (NOW - MTIME) / 60 ))
  fi
  echo "  Silent for: ${IDLE_MINUTES} minutes"

  if [ "$IDLE_MINUTES" -lt "$WARN_MINUTES" ]; then
    echo "  ✅ Healthy (${IDLE_MINUTES}min < ${WARN_MINUTES}min)"
    COUNT_HEALTHY=$((COUNT_HEALTHY + 1))
    continue
  fi

  # Build task list string
  TASK_LIST=""
  FIRST_TASK_ID=""
  while IFS= read -r task_line; do
    tid="${task_line%%:*}"
    ttitle="${task_line#*:}"
    [ -z "$FIRST_TASK_ID" ] && FIRST_TASK_ID="$tid"
    TASK_LIST="${TASK_LIST}[${tid}: ${ttitle}] "
  done <<< "$RUNNING_TASKS"

  # ── Three-tier logic ──

  if [ "$IDLE_MINUTES" -ge "$DEAD_MINUTES" ]; then
    echo "  🔴 DEAD: ${IDLE_MINUTES}min >= ${DEAD_MINUTES}min"
    COUNT_DEAD=$((COUNT_DEAD + 1))

    if $DRY_RUN; then
      echo "  [DRY-RUN] Would patch agent offline + handle tasks"
    else
      patch_agent_offline "$agent"

      while IFS= read -r task_line; do
        tid="${task_line%%:*}"
        ttitle="${task_line#*:}"
        retry_count=$(get_retry_count "$tid")
        cooled=$(is_redispatch_cooled_down "$tid")

        if [ "$retry_count" -lt "$MAX_AUTO_RETRY" ] && [ "$cooled" = "yes" ]; then
          new_count=$(increment_retry_count "$tid")
          if auto_redispatch "$tid" "$new_count"; then
            ALERT_MSG="🔄 [Auto-redispatch] Agent ${agent} silent ${IDLE_MINUTES}min. Task [${tid}] reset and re-dispatched (attempt #${new_count})"
          else
            patch_task_blocked "$tid" "Auto-redispatch failed, manual intervention needed"
            ALERT_MSG="🔴 [Dead] Agent ${agent} silent ${IDLE_MINUTES}min. Task [${tid}: ${ttitle}] auto-redispatch failed — marked blocked"
          fi
        elif [ "$cooled" != "yes" ]; then
          ALERT_MSG="⏳ [Cooling down] Agent ${agent} silent ${IDLE_MINUTES}min. Task [${tid}] last dispatched ${cooled#no:} ago — cooldown active"
        else
          patch_task_blocked "$tid" "Exceeded max auto-redispatch (${MAX_AUTO_RETRY}x) — manual intervention needed"
          ALERT_MSG="🔴 [Escalate] Agent ${agent} silent ${IDLE_MINUTES}min. Task [${tid}] exceeded ${MAX_AUTO_RETRY} redispatch attempts — blocked, needs manual review"
        fi

        send_alert "$ALERT_MSG"
      done <<< "$RUNNING_TASKS"
    fi

  elif [ "$IDLE_MINUTES" -ge "$ASK_MINUTES" ]; then
    echo "  🔍 ASK: ${IDLE_MINUTES}min >= ${ASK_MINUTES}min"
    COUNT_ASK=$((COUNT_ASK + 1))
    ALERT_MSG="🔍 [Checking] Agent ${agent} has been silent ${IDLE_MINUTES}min. Querying agent status. (tasks: ${TASK_LIST})"

    if $DRY_RUN; then
      echo "  [DRY-RUN] Would alert + ask agent"
    else
      send_alert "$ALERT_MSG"
      ask_agent "$agent" "$IDLE_MINUTES"
    fi

  else
    echo "  ⚠️  WARN: ${IDLE_MINUTES}min >= ${WARN_MINUTES}min"
    COUNT_WARN=$((COUNT_WARN + 1))
    ALERT_MSG="⚠️ [Warning] Agent ${agent} has been silent ${IDLE_MINUTES}min. (tasks: ${TASK_LIST})"

    if $DRY_RUN; then
      echo "  [DRY-RUN] Would send warning alert"
    else
      send_alert "$ALERT_MSG"
    fi
  fi
done

# ============================================================
# Summary
# ============================================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📊 Summary: checked ${#AGENTS[@]} agents"
echo "   ✅ Healthy: ${COUNT_HEALTHY}"
echo "   ⚠️  Warning (>=${WARN_MINUTES}min): ${COUNT_WARN}"
echo "   🔍 Queried (>=${ASK_MINUTES}min): ${COUNT_ASK}"
echo "   🔴 Dead (>=${DEAD_MINUTES}min): ${COUNT_DEAD}"
echo "   ℹ️  Skipped: ${COUNT_SKIP}"
$DRY_RUN && echo "   (DRY-RUN — no data was modified)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

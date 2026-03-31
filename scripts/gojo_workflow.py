#!/usr/bin/env python3
"""
gojo_workflow.py — QA reviewer (Gojo) workflow script

Usage:
  python gojo_workflow.py start <review_task_id> <task_id>
      Begin review: marks review task as running, reads task details.

  python gojo_workflow.py pass <review_task_id> <task_id> <next_step> <title> <output_summary>
      Review passed: marks task done and routes to next_step.
      next_step can be:
        "tyg"            → notify user via IM
        "kira"/"rei"...  → sessions_send to that agent

  python gojo_workflow.py fail <review_task_id> <task_id> <orig_agent> <feedback>
      Review failed: send rework request (≤3 rounds) or mark qafailed (>3 rounds).

Examples:
  python gojo_workflow.py start review_task_001_r1 task_001
  python gojo_workflow.py pass review_task_001_r1 task_001 tyg "Data Analysis" "Result complete"
  python gojo_workflow.py pass review_task_001_r1 task_001 rei "Raw Data" "Structured for writing"
  python gojo_workflow.py fail review_task_001_r1 task_001 kira "Source not cited, please add"

Environment variables:
  SUPABASE_URL        — Supabase URL (if using Supabase backend)
  SUPABASE_ANON_KEY   — Supabase anon key
  NERV_DB_PATH        — SQLite path (default: ./nerv.db)
  GATEWAY_URL         — OpenClaw gateway (default: http://localhost:18789)
  GATEWAY_TOKEN       — OpenClaw gateway token
  NOTIFY_TARGET       — IM user ID for user-facing notifications
  DB_SH               — Path to db.sh (default: ./db.sh)
"""

import sys
import os
import re
import subprocess
import json
import urllib.request
import urllib.error

# ── Configuration ────────────────────────────────────────────
GATEWAY_URL   = os.environ.get("GATEWAY_URL",   "http://localhost:18789")
GATEWAY_TOKEN = os.environ.get("GATEWAY_TOKEN", "")
NOTIFY_TARGET = os.environ.get("NOTIFY_TARGET", "")  # IM user/channel ID for user notifications

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_SH        = os.environ.get("DB_SH", os.path.join(_SCRIPT_DIR, "db.sh"))
sys.path.insert(0, _SCRIPT_DIR)
import db as _db

# Agent name → session key mapping
# Adjust this to match your OpenClaw agent configuration
AGENT_SESSION_KEYS = {
    "kira":  "agent:kira:main",
    "asuka": "agent:asuka:main",
    "rei":   "agent:rei:main",
    "l":     "agent:l:main",
    "gojo":  "agent:gojo:main",
}

MAX_REVIEW_ROUNDS = 3


# ── Utilities ────────────────────────────────────────────────

def run_sh(*args, capture=True):
    cmd = ["bash", DB_SH] + list(args)
    print(f"  🔧 Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=capture, text=True)
    if result.stdout:
        print(f"  📤 Output: {result.stdout.strip()}")
    if result.stderr:
        print(f"  ⚠️  stderr: {result.stderr.strip()}")
    return result.returncode, result.stdout, result.stderr

def run_sh_must(*args):
    code, stdout, stderr = run_sh(*args)
    if code != 0:
        print(f"❌ Command failed (exit {code})")
        sys.exit(code)
    return stdout

def parse_next_task(idle_output):
    match = re.search(r'NEXT_TASK task_id=(\S+)(?:\s+title=(.+))?', idle_output)
    if match:
        task_id = match.group(1)
        title = (match.group(2) or "").strip()
        print(f"⏭️  [NEXT_TASK] task_id={task_id} title={title}")
        return task_id, title
    return None, None

def gateway_sessions_send(session_key, message):
    """
    Send a message to an agent session.
    Primary: openclaw agent CLI
    Fallback: gateway /tools/invoke
    Fallback2: output [LLM_SESSIONS_SEND] marker for manual handling
    """
    agent_id = None
    m = re.match(r"agent:([^:]+):main", session_key)
    if m:
        agent_id = m.group(1)

    if agent_id:
        print(f"  🚀 openclaw agent → {agent_id}")
        try:
            r = subprocess.run(
                ["openclaw", "agent", "--agent", agent_id, "-m", message, "--timeout", "30"],
                capture_output=True, text=True, timeout=35
            )
            if r.returncode == 0:
                print(f"  ✅ Sent (agent={agent_id})")
                return True
            else:
                print(f"  ⚠️  openclaw agent failed (code={r.returncode}), falling back")
        except Exception as e:
            print(f"  ⚠️  openclaw agent error: {e}, falling back")

    # Fallback: gateway
    url = f"{GATEWAY_URL}/tools/invoke"
    payload = json.dumps({
        "tool": "sessions_send",
        "args": {"sessionKey": session_key, "message": message, "timeoutSeconds": 0}
    }).encode()
    headers = {"Authorization": f"Bearer {GATEWAY_TOKEN}", "Content-Type": "application/json"}
    try:
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"  ✅ gateway sessions_send succeeded")
            return True
    except Exception as e:
        print(f"  ❌ gateway failed: {e}")

    # Fallback2: LLM marker
    print(f"\n[LLM_SESSIONS_SEND] sessionKey={session_key}")
    print("====")
    print(message)
    print("====\n")
    return False

def notify_user(message):
    """
    Send IM notification to user.
    Tries gateway dx/message send first, then outputs marker.
    """
    if not NOTIFY_TARGET:
        print(f"  ⚠️  NOTIFY_TARGET not set — printing notification for manual delivery:")
        print(f"\n[USER_NOTIFICATION]\n{message}\n")
        return False

    url = f"{GATEWAY_URL}/tools/invoke"
    payload = json.dumps({
        "tool": "message",
        "args": {"action": "send", "target": NOTIFY_TARGET, "message": message}
    }).encode()
    headers = {"Authorization": f"Bearer {GATEWAY_TOKEN}", "Content-Type": "application/json"}
    try:
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"  ✅ User notification sent")
            return True
    except Exception as e:
        print(f"  ❌ User notification failed: {e}")
        print(f"\n[USER_NOTIFICATION]\n{message}\n")
        return False

def resolve_next_step(next_step_raw):
    """
    Parse next_step into (action_type, agent_name_or_none, session_key_or_none)
    action_type: "user" | "agent" | "unknown"
    """
    s = next_step_raw.strip().lower()

    if s in ("tyg", "user", "notify_user"):
        return "user", None, None

    if s in AGENT_SESSION_KEYS and s != "gojo":
        return "agent", s, AGENT_SESSION_KEYS[s]

    # "route_to:<agent>" format
    m = re.match(r"route_to:(\w+)", s)
    if m:
        agent_name = m.group(1)
        sk = AGENT_SESSION_KEYS.get(agent_name)
        return ("agent", agent_name, sk) if sk else ("unknown", agent_name, None)

    return "unknown", None, None


# ── Commands ─────────────────────────────────────────────────

def cmd_start(review_task_id, task_id):
    print(f"\n🔍 [gojo start] review={review_task_id} task={task_id}")
    print("-" * 60)

    run_sh_must("review-start", review_task_id)
    run_sh_must("gojo", "busy", f"reviewing:{task_id}")

    record = _db.task_get(task_id)
    if record:
        print("\n" + "=" * 60)
        print(f"📋 Task details for review:")
        print(f"  task_id:       {task_id}")
        print(f"  review_id:     {review_task_id}")
        print(f"  agent:         {record.get('assigned_to', '?')}")
        print(f"  status:        {record.get('status', '?')}")
        print(f"  review_round:  {record.get('review_round', '?')}")
        print(f"  requirement:   {record.get('input_summary', '?')}")
        print(f"  output:        {record.get('output_summary', '?')}")
        print("=" * 60)
    else:
        print(f"  ⚠️  Task {task_id} not found in DB — check manually")

    print(f"\n✅ Review ready — awaiting Gojo's decision")


def cmd_pass(review_task_id, task_id, next_step, title, output_summary):
    print(f"\n✅ [gojo pass] review={review_task_id} task={task_id}")
    print(f"   next_step={next_step}  title={title}")
    print("-" * 60)

    # 1. Mark task done
    run_sh_must("log-update", task_id, "done", "Review passed")

    # 2. Close review task
    run_sh_must("review-pass", review_task_id, "Passed")

    # 3. Route
    action_type, agent_name, session_key = resolve_next_step(next_step)

    if action_type == "user":
        msg = (
            f"[Gojo✅] {title} — Passed\n\n"
            f"📊 Summary:\n\n"
            f"• {output_summary}"
        )
        notify_user(msg)

    elif action_type == "agent":
        if session_key:
            transfer_msg = (
                f"【Task Handoff from Gojo】\n"
                f"task_id: {task_id}\n"
                f"Title: {title}\n"
                f"Status: Approved\n"
                f"Output: {output_summary}\n"
                f"Please proceed with the next step."
            )
            print(f"  📨 Routing to {agent_name} ({session_key})")
            gateway_sessions_send(session_key, transfer_msg)
        else:
            print(f"  ❌ Unknown agent: {agent_name}")
            print(f"[LLM_MANUAL] Route to {agent_name} manually: task={task_id}")
    else:
        print(f"  ⚠️  Cannot resolve next_step='{next_step}' — manual routing needed")

    # 4. Set gojo idle, check queue
    code, idle_out, _ = run_sh("gojo", "idle", f"done:review:{task_id}")
    if code != 0:
        sys.exit(code)

    next_id, next_title = parse_next_task(idle_out)
    if next_id:
        print(f"\n⏭️  NEXT_TASK task_id={next_id} title={next_title}")

    print(f"\n✅ [gojo pass] Task {task_id} approved and routed to '{next_step}'")


def cmd_fail(review_task_id, task_id, orig_agent, feedback):
    print(f"\n❌ [gojo fail] review={review_task_id} task={task_id}")
    print(f"   orig_agent={orig_agent}  feedback={feedback}")
    print("-" * 60)

    # Get current review_round
    record = _db.task_get(task_id)
    current_round = int(record.get("review_round", 1)) if record else 1
    task_title    = record.get("title", task_id) if record else task_id
    new_round     = current_round + 1

    print(f"   review_round: {current_round} → {new_round}")

    if new_round <= MAX_REVIEW_ROUNDS:
        # Send back for rework
        print(f"\n🔄 Rework request (round {new_round})")

        run_sh_must("log-update", task_id, "running",
                    f"[Rework #{new_round}] {feedback}", str(new_round))
        run_sh_must("review-close", review_task_id, f"Rejected round {new_round}")

        orig_sk = AGENT_SESSION_KEYS.get(orig_agent.lower())
        if orig_sk:
            rework_msg = (
                f"【Rework Request】task_id: {task_id}  retry=true\n"
                f"Gojo review feedback (round {new_round}):\n{feedback}\n\n"
                f"Please fix the issues and re-submit via agent_workflow.py done."
            )
            print(f"  📨 Notifying {orig_agent} for rework")
            gateway_sessions_send(orig_sk, rework_msg)
        else:
            print(f"  ❌ Unknown agent: {orig_agent}")
            print(f"[LLM_MANUAL] Notify {orig_agent} to rework task={task_id}")

        print(f"   (No user notification — silent rework)")

    else:
        # Escalate to qafailed
        print(f"\n🚨 QA failed (exceeded {MAX_REVIEW_ROUNDS} rounds)")

        run_sh_must("log-update", task_id, "qafailed",
                    f"[QA Failed after {MAX_REVIEW_ROUNDS} rounds] {feedback}", "3")
        run_sh_must("review-close", review_task_id, "qafailed")

        alert = (
            f"[Gojo🚨] {task_title} — QA Failed\n\n"
            f"Rejected {MAX_REVIEW_ROUNDS} times. Final feedback:\n{feedback}\n\n"
            f"Please review and decide next action."
        )
        notify_user(alert)

    # Set gojo idle, check queue
    code, idle_out, _ = run_sh("gojo", "idle", f"done:review:{task_id}")
    if code != 0:
        sys.exit(code)

    next_id, next_title = parse_next_task(idle_out)
    if next_id:
        print(f"\n⏭️  NEXT_TASK task_id={next_id} title={next_title}")

    if new_round <= MAX_REVIEW_ROUNDS:
        print(f"\n✅ [gojo fail] Task {task_id} sent back for rework (round {new_round})")
    else:
        print(f"\n✅ [gojo fail] Task {task_id} marked qafailed, user notified")


# ── Entry point ───────────────────────────────────────────────

def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)

    cmd = args[0]

    if cmd == "start":
        if len(args) < 3:
            print("Usage: gojo_workflow.py start <review_task_id> <task_id>")
            sys.exit(1)
        cmd_start(args[1], args[2])

    elif cmd == "pass":
        if len(args) < 6:
            print("Usage: gojo_workflow.py pass <review_task_id> <task_id> <next_step> <title> <output>")
            sys.exit(1)
        cmd_pass(args[1], args[2], args[3], args[4], args[5])

    elif cmd == "fail":
        if len(args) < 5:
            print("Usage: gojo_workflow.py fail <review_task_id> <task_id> <orig_agent> <feedback>")
            sys.exit(1)
        cmd_fail(args[1], args[2], args[3], args[4])

    else:
        print(f"Unknown command: {cmd}")
        print("Valid commands: start, pass, fail")
        sys.exit(1)


if __name__ == "__main__":
    main()

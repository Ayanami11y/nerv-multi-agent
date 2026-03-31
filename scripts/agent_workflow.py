#!/usr/bin/env python3
"""
agent_workflow.py — Agent-side workflow script (kira/asuka/rei/l and similar)

Usage:
  python agent_workflow.py start <agent> <task_id> <description> [--retry]
      Called when task begins. Dedup check + set status=running + set agent busy.

  python agent_workflow.py done <agent> <task_id> <output_summary> <next_step> [title] [input_summary]
      Task complete. Submits to QA reviewer (Gojo).

  python agent_workflow.py rework <agent> <task_id> <rework_summary> [title] [input_summary]
      Rework complete. Re-submits to QA reviewer.

  python agent_workflow.py skip <agent> <task_id> <output_summary>
      Skip QA review and mark directly done. Only for internal/config tasks.

Environment variables required:
  SUPABASE_URL        — Your Supabase project URL
  SUPABASE_ANON_KEY   — Your Supabase anon key
  GATEWAY_URL         — OpenClaw gateway URL (default: http://localhost:18789)
  GATEWAY_TOKEN       — OpenClaw gateway token
  GOJO_SESSION_KEY    — Session key for QA reviewer (e.g., agent:gojo:main)
  USER_NOTIFY_TARGET  — User notification target (IM user ID or channel)
"""

import sys
import os
import re
import subprocess
import json
import urllib.request
import urllib.error
from datetime import datetime, timezone

# ===== Configuration (from environment) =====
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")
GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://localhost:18789")
GATEWAY_TOKEN = os.environ.get("GATEWAY_TOKEN", "")
GOJO_SESSION_KEY = os.environ.get("GOJO_SESSION_KEY", "agent:gojo:main")
UPDATE_SH = os.path.join(os.path.dirname(__file__), "update_supabase.sh")


# ===== Utilities =====

def run_sh(*args, capture=True):
    """Run update_supabase.sh with given args. Returns (returncode, stdout, stderr)."""
    cmd = ["bash", UPDATE_SH] + list(args)
    print(f"  🔧 Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=capture, text=True)
    if result.stdout:
        print(f"  📤 Output: {result.stdout.strip()}")
    if result.stderr:
        print(f"  ⚠️  stderr: {result.stderr.strip()}")
    return result.returncode, result.stdout, result.stderr


def run_sh_must(*args):
    """Run update_supabase.sh; exit with non-zero on failure."""
    code, stdout, stderr = run_sh(*args)
    if code != 0:
        print(f"❌ Command failed (exit {code})")
        sys.exit(code)
    return stdout


def supabase_get(path):
    """GET request to Supabase REST API."""
    url = f"{SUPABASE_URL}{path}"
    req = urllib.request.Request(url, headers={
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"  ⚠️  Supabase GET failed: {e}")
        return None


def get_task_status(task_id):
    """Get current task status from database."""
    rows = supabase_get(f"/rest/v1/task_logs?task_id=eq.{task_id}&select=status,review_round&limit=1")
    if rows:
        return rows[0].get("status"), rows[0].get("review_round", 0)
    return None, 0


def parse_next_task(idle_output):
    """Parse NEXT_TASK from idle script output."""
    match = re.search(r'NEXT_TASK task_id=(\S+)(?:\s+title=(.+))?', idle_output)
    if match:
        task_id = match.group(1)
        title = (match.group(2) or "").strip()
        print(f"⏭️  [NEXT_TASK] task_id={task_id} title={title}")
        return task_id, title
    return None, None


def send_to_gojo(session_key, message):
    """
    Send message to QA reviewer.
    Primary: openclaw agent CLI
    Fallback: output [LLM_SESSIONS_SEND] marker for manual handling
    """
    agent_id = None
    m = re.match(r"agent:([^:]+):main", session_key)
    if m:
        agent_id = m.group(1)

    if agent_id:
        print(f"  🚀 Sending via openclaw agent → {agent_id}")
        try:
            r = subprocess.run(
                ["openclaw", "agent", "--agent", agent_id, "-m", message, "--timeout", "30"],
                capture_output=True, text=True, timeout=35
            )
            if r.returncode == 0:
                print(f"  ✅ Sent successfully")
                return True
            else:
                print(f"  ⚠️  openclaw agent returned {r.returncode}")
        except Exception as e:
            print(f"  ⚠️  openclaw agent error: {e}")

    # Fallback: output LLM_SESSIONS_SEND marker
    print(f"\n[LLM_SESSIONS_SEND] sessionKey={session_key}")
    print("====")
    print(message)
    print("====\n")
    return False


# ===== Commands =====

def cmd_start(agent, task_id, description, retry=False):
    """Mark task as started."""
    print(f"\n{'='*50}")
    print(f"🚀 Starting task: {task_id} (agent={agent})")
    print(f"   Description: {description}")
    print(f"   retry={retry}")
    print(f"{'='*50}\n")

    # Dedup check (skip if retry)
    if not retry:
        status, _ = get_task_status(task_id)
        if status == "running":
            print(f"⚠️  Task {task_id} already running. Use --retry to force restart.")
            print("ℹ️  Proceeding (assuming this is a continuation).")
        elif status in ("done", "qafailed"):
            print(f"❌ Task {task_id} already in terminal state: {status}")
            sys.exit(1)

    run_sh_must(agent, "busy", task_id)
    run_sh_must("log-update", task_id, "running", "")
    print(f"\n✅ Task {task_id} is now running.")


def cmd_done(agent, task_id, output_summary, next_step, title="", input_summary=""):
    """Submit completed task for QA review."""
    print(f"\n{'='*50}")
    print(f"✅ Task done: {task_id} (agent={agent})")
    print(f"   Output: {output_summary[:100]}...")
    print(f"   Next step: {next_step}")
    print(f"{'='*50}\n")

    # Submit to review
    review_output = run_sh_must("log-update", task_id, "review", output_summary)

    # Get current review round
    _, review_round = get_task_status(task_id)
    review_round = review_round or 1
    review_task_id = f"review_{task_id}_r{review_round}"

    # Build review request message
    review_msg = f"""【Review Request】task_id: {task_id}
Executing agent: {agent}
Review task ID: {review_task_id}
Task title: {title or task_id}
Output summary: {output_summary}
Original requirement: {input_summary or '(see task_logs)'}
next_step: {next_step}
review_round: {review_round}

Please review and call gojo_workflow.py pass or fail."""

    print(f"\n📨 Sending review request to QA reviewer...")
    send_to_gojo(GOJO_SESSION_KEY, review_msg)
    print(f"\n✅ Review request sent. Task {task_id} is now in review.")


def cmd_rework(agent, task_id, rework_summary, title="", input_summary=""):
    """Re-submit after rework."""
    print(f"\n{'='*50}")
    print(f"🔄 Rework complete: {task_id} (agent={agent})")
    print(f"{'='*50}\n")

    run_sh_must("log-review-increment", task_id, rework_summary)

    _, review_round = get_task_status(task_id)
    review_round = review_round or 1
    review_task_id = f"review_{task_id}_r{review_round}"

    review_msg = f"""【Review Request】task_id: {task_id}
Executing agent: {agent}
Review task ID: {review_task_id}
Task title: {title or task_id}
Output summary: {rework_summary}
Original requirement: {input_summary or '(see task_logs)'}
review_round: {review_round}

Rework completed. Please re-review."""

    print(f"\n📨 Re-sending review request...")
    send_to_gojo(GOJO_SESSION_KEY, review_msg)
    print(f"\n✅ Rework submitted for review.")


def cmd_skip(agent, task_id, output_summary):
    """Skip QA review and mark task done directly. Internal/config tasks only."""
    print(f"\n{'='*50}")
    print(f"⏭️  Skipping review: {task_id} (agent={agent})")
    print(f"   Output: {output_summary}")
    print(f"{'='*50}\n")

    run_sh_must("log-update", task_id, "done", output_summary, "--skip-review")

    # Set agent idle and check for next task
    idle_output = run_sh_must(agent, "idle", f"done (skip): {task_id}")
    next_id, next_title = parse_next_task(idle_output)
    if next_id:
        print(f"\n⏭️  NEXT_TASK task_id={next_id} title={next_title}")
        print("   Proceed to execute this task immediately.")

    print(f"\n✅ Task {task_id} done (skipped review).")


# ===== Entry point =====

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "start":
        if len(sys.argv) < 5:
            print("Usage: agent_workflow.py start <agent> <task_id> <description> [--retry]")
            sys.exit(1)
        agent, task_id, description = sys.argv[2], sys.argv[3], sys.argv[4]
        retry = "--retry" in sys.argv
        cmd_start(agent, task_id, description, retry)

    elif cmd == "done":
        if len(sys.argv) < 7:
            print("Usage: agent_workflow.py done <agent> <task_id> <output> <next_step> [title] [input_summary]")
            sys.exit(1)
        agent, task_id, output, next_step = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
        title = sys.argv[6] if len(sys.argv) > 6 else ""
        input_summary = sys.argv[7] if len(sys.argv) > 7 else ""
        cmd_done(agent, task_id, output, next_step, title, input_summary)

    elif cmd == "rework":
        if len(sys.argv) < 5:
            print("Usage: agent_workflow.py rework <agent> <task_id> <summary> [title] [input_summary]")
            sys.exit(1)
        agent, task_id, summary = sys.argv[2], sys.argv[3], sys.argv[4]
        title = sys.argv[5] if len(sys.argv) > 5 else ""
        input_summary = sys.argv[6] if len(sys.argv) > 6 else ""
        cmd_rework(agent, task_id, summary, title, input_summary)

    elif cmd == "skip":
        if len(sys.argv) < 5:
            print("Usage: agent_workflow.py skip <agent> <task_id> <output_summary>")
            sys.exit(1)
        cmd_skip(sys.argv[2], sys.argv[3], sys.argv[4])

    else:
        print(f"Unknown command: {cmd}")
        print("Valid commands: start, done, rework, skip")
        sys.exit(1)


if __name__ == "__main__":
    main()

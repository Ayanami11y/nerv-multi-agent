#!/usr/bin/env python3
"""
agent_workflow.py — Agent-side workflow script

Usage:
  python agent_workflow.py start <agent> <task_id> <description> [--retry]
      Mark task as running + set agent busy. Dedup check on first call.

  python agent_workflow.py done <agent> <task_id> <output_summary> <next_step> [title] [input_summary]
      Task complete. Submits to QA reviewer (Gojo) for review.

  python agent_workflow.py rework <agent> <task_id> <rework_summary> [title] [input_summary]
      Rework complete. Re-submits to QA reviewer.

  python agent_workflow.py idle <agent> [note]
      Set agent idle, check for queued tasks (NEXT_TASK).

  python agent_workflow.py skip <agent> <task_id> <output_summary>
      Skip QA review and mark done directly. Internal/config tasks only.

Environment variables:
  GATEWAY_URL         — OpenClaw gateway URL (default: http://localhost:18789)
  GATEWAY_TOKEN       — OpenClaw gateway token
  GOJO_SESSION_KEY    — Session key for QA reviewer (default: agent:gojo:main)
  NOTIFY_TARGET       — User notification target (IM user ID or channel)
  NERV_DB_PATH        — SQLite DB path (default: ./nerv.db)
  SUPABASE_URL        — Supabase project URL (optional, enables Supabase backend)
  SUPABASE_ANON_KEY   — Supabase anon key (optional)
"""

import sys
import os
import re
import subprocess
import json

# ── Bootstrap db.py path ─────────────────────────────────────
_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import db as _db

# ── Configuration ─────────────────────────────────────────────
GATEWAY_URL      = os.environ.get("GATEWAY_URL",      "http://localhost:18789")
GATEWAY_TOKEN    = os.environ.get("GATEWAY_TOKEN",    "")
GOJO_SESSION_KEY = os.environ.get("GOJO_SESSION_KEY", "agent:gojo:main")
NOTIFY_TARGET    = os.environ.get("NOTIFY_TARGET",    "")


# ══════════════════════════════════════════════════════════════
# Utilities
# ══════════════════════════════════════════════════════════════

def send_to_agent(session_key: str, message: str) -> bool:
    """
    Send a message to an agent via openclaw CLI.
    Falls back to printing [LLM_SESSIONS_SEND] marker if CLI unavailable.
    """
    agent_id = None
    m = re.match(r"agent:([^:]+):main", session_key)
    if m:
        agent_id = m.group(1)

    if agent_id:
        print(f"  → Sending via openclaw agent → {agent_id}")
        try:
            r = subprocess.run(
                ["openclaw", "agent", "--agent", agent_id, "-m", message, "--timeout", "30"],
                capture_output=True, text=True, timeout=35
            )
            if r.returncode == 0:
                print("  ✅ Sent successfully")
                return True
            print(f"  ⚠️  openclaw agent returned {r.returncode}: {r.stderr.strip()}")
        except FileNotFoundError:
            print("  ⚠️  openclaw not found in PATH")
        except Exception as e:
            print(f"  ⚠️  openclaw error: {e}")

    # Fallback: LLM marker (the calling agent's LLM will act on this)
    print(f"\n[LLM_SESSIONS_SEND] sessionKey={session_key}")
    print("====")
    print(message)
    print("====\n")
    return False


def notify_user(message: str):
    """Send a notification to the user via OpenClaw gateway."""
    if not NOTIFY_TARGET:
        print(f"  ⚠️  NOTIFY_TARGET not set — skipping user notification")
        print(f"      Message: {message}")
        return
    send_to_agent(NOTIFY_TARGET, message)


def check_next_task(agent: str):
    """Check for queued waiting tasks and print NEXT_TASK if found."""
    waiting = _db.task_list(limit=100)
    for t in waiting:
        if t.get("assigned_to") == agent and t.get("status") == "waiting":
            print(f"\n⏭️  NEXT_TASK task_id={t['task_id']} title={t.get('title', '')}")
            print("   Proceed to execute this task next.")
            return t["task_id"]
    return None


# ══════════════════════════════════════════════════════════════
# Commands
# ══════════════════════════════════════════════════════════════

def cmd_start(agent: str, task_id: str, description: str, retry: bool = False):
    """Mark task as running and agent as busy."""
    print(f"\n{'='*52}")
    print(f"🚀 START  {task_id}  (agent={agent})")
    print(f"   {description}")
    print(f"{'='*52}\n")

    # Dedup check
    if not retry:
        task = _db.task_get(task_id)
        if task:
            if task["status"] == "running":
                print(f"ℹ️  Task already running — continuing (use --retry to silence this)")
            elif task["status"] in ("done", "qafailed", "cancelled"):
                print(f"❌ Task already in terminal state: {task['status']}")
                sys.exit(1)

    _db.task_update(task_id, "running", description)
    _db.agent_update(agent, status="busy", last_task=task_id)
    print(f"✅ Task {task_id} → running | {agent} → busy")


def cmd_done(agent: str, task_id: str, output_summary: str,
             next_step: str, title: str = "", input_summary: str = ""):
    """Submit completed task to QA reviewer."""
    print(f"\n{'='*52}")
    print(f"✅ DONE   {task_id}  (agent={agent})")
    print(f"   Output: {output_summary[:120]}")
    print(f"   Next:   {next_step}")
    print(f"{'='*52}\n")

    # Update task → review
    _db.task_update(task_id, "review", output_summary)

    # Get review round
    task = _db.task_get(task_id)
    review_round = (task or {}).get("review_round") or 1
    review_task_id = f"review_{task_id}_r{review_round}"

    # Register review task for Gojo
    try:
        _db.task_new(
            task_id       = review_task_id,
            assigned_to   = "gojo",
            title         = f"Review: {title or task_id}",
            input_summary = f"Review task {task_id} round {review_round}",
            next_step     = next_step,
        )
    except Exception:
        pass  # Review task may already exist on retry

    review_msg = f"""【Review Request】task_id: {task_id}
Agent: {agent}
Review task ID: {review_task_id}
Title: {title or task_id}
Output: {output_summary}
Requirement: {input_summary or '(see task_logs)'}
next_step: {next_step}
review_round: {review_round}

Please run: python gojo_workflow.py start {review_task_id}"""

    print(f"📨 Sending review request to Gojo...")
    send_to_agent(GOJO_SESSION_KEY, review_msg)
    print(f"\n✅ Task {task_id} → review (round {review_round})")


def cmd_rework(agent: str, task_id: str, rework_summary: str,
               title: str = "", input_summary: str = ""):
    """Re-submit after rework."""
    print(f"\n{'='*52}")
    print(f"🔄 REWORK {task_id}  (agent={agent})")
    print(f"{'='*52}\n")

    _db.task_review_increment(task_id, rework_summary)

    task = _db.task_get(task_id)
    review_round = (task or {}).get("review_round") or 1
    review_task_id = f"review_{task_id}_r{review_round}"

    try:
        _db.task_new(
            task_id       = review_task_id,
            assigned_to   = "gojo",
            title         = f"Review: {title or task_id}",
            input_summary = f"Rework of task {task_id} round {review_round}",
            next_step     = (task or {}).get("next_step", "tyg"),
        )
    except Exception:
        pass

    review_msg = f"""【Review Request】task_id: {task_id}
Agent: {agent}
Review task ID: {review_task_id}
Title: {title or task_id}
Rework summary: {rework_summary}
review_round: {review_round}

Rework completed. Please re-review.
Run: python gojo_workflow.py start {review_task_id}"""

    print(f"📨 Re-sending to Gojo...")
    send_to_agent(GOJO_SESSION_KEY, review_msg)
    print(f"\n✅ Rework submitted (round {review_round})")


def cmd_idle(agent: str, note: str = ""):
    """Set agent idle and check for queued tasks."""
    print(f"\n{'='*52}")
    print(f"💤 IDLE   {agent}  {note}")
    print(f"{'='*52}\n")

    _db.agent_update(agent, status="idle")
    print(f"✅ {agent} → idle")
    check_next_task(agent)


def cmd_skip(agent: str, task_id: str, output_summary: str):
    """Skip QA review — for internal/config tasks only."""
    print(f"\n{'='*52}")
    print(f"⏭️  SKIP   {task_id}  (agent={agent})")
    print(f"   ⚠️  QA review bypassed")
    print(f"{'='*52}\n")

    _db.task_update(task_id, "done", output_summary)
    _db.agent_update(agent, status="idle", last_task=task_id)
    print(f"✅ Task {task_id} → done (skipped review)")
    check_next_task(agent)


# ══════════════════════════════════════════════════════════════
# Entry point
# ══════════════════════════════════════════════════════════════

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "start":
        if len(sys.argv) < 5:
            print("Usage: agent_workflow.py start <agent> <task_id> <description> [--retry]")
            sys.exit(1)
        cmd_start(sys.argv[2], sys.argv[3], sys.argv[4], "--retry" in sys.argv)

    elif cmd == "done":
        if len(sys.argv) < 7:
            print("Usage: agent_workflow.py done <agent> <task_id> <output> <next_step> [title] [input_summary]")
            sys.exit(1)
        cmd_done(
            sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5],
            sys.argv[6] if len(sys.argv) > 6 else "",
            sys.argv[7] if len(sys.argv) > 7 else "",
        )

    elif cmd == "rework":
        if len(sys.argv) < 5:
            print("Usage: agent_workflow.py rework <agent> <task_id> <summary> [title] [input]")
            sys.exit(1)
        cmd_rework(
            sys.argv[2], sys.argv[3], sys.argv[4],
            sys.argv[5] if len(sys.argv) > 5 else "",
            sys.argv[6] if len(sys.argv) > 6 else "",
        )

    elif cmd == "idle":
        if len(sys.argv) < 3:
            print("Usage: agent_workflow.py idle <agent> [note]")
            sys.exit(1)
        cmd_idle(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")

    elif cmd == "skip":
        if len(sys.argv) < 5:
            print("Usage: agent_workflow.py skip <agent> <task_id> <output_summary>")
            sys.exit(1)
        cmd_skip(sys.argv[2], sys.argv[3], sys.argv[4])

    else:
        print(f"❌ Unknown command: {cmd}")
        print("Valid: start / done / rework / idle / skip")
        sys.exit(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
db.py — Unified database access layer for NERV.

Supports two backends, selected by environment:
  - SQLite (default, zero-config)  — set NERV_DB_PATH or defaults to nerv.db
  - Supabase (production/cloud)    — set SUPABASE_URL + SUPABASE_ANON_KEY

Usage:
  python db.py task get <task_id>
  python db.py task list [--status running] [--agent kira]
  python db.py task new <task_id> <agent> <title> <input_summary> <next_step>
  python db.py task update <task_id> <status> [output_summary] [--review-round N] [--skip-review]
  python db.py task review-increment <task_id> [output_summary]
  python db.py agent get <agent_id>
  python db.py agent list
  python db.py agent update <agent_id> <status> [last_task]
  python db.py init        — Initialize SQLite schema (SQLite only)
"""

import os
import sys
import json
import sqlite3
import urllib.request
import urllib.error
from datetime import datetime, timezone

# ── Backend detection ────────────────────────────────────────

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")
NERV_DB_PATH = os.environ.get("NERV_DB_PATH", os.path.join(os.path.dirname(__file__), "nerv.db"))

USE_SUPABASE = bool(SUPABASE_URL and SUPABASE_ANON_KEY)

def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# ── SQLite helpers ───────────────────────────────────────────

def sqlite_conn():
    return sqlite3.connect(NERV_DB_PATH)

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS task_logs (
    task_id         TEXT PRIMARY KEY,
    title           TEXT NOT NULL DEFAULT '',
    assigned_to     TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'waiting',
    input_summary   TEXT NOT NULL DEFAULT '',
    output_summary  TEXT NOT NULL DEFAULT '',
    next_step       TEXT NOT NULL DEFAULT 'tyg',
    review_round    INTEGER NOT NULL DEFAULT 0,
    created_by      TEXT NOT NULL DEFAULT 'tyg',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS agent_status (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    role        TEXT NOT NULL DEFAULT '',
    emoji       TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'idle',
    last_task   TEXT NOT NULL DEFAULT '',
    last_active TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS timeline_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id    TEXT NOT NULL DEFAULT '',
    agent_name  TEXT NOT NULL DEFAULT '',
    event       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

DEFAULT_AGENTS = [
    ("kira",  "Kira",  "Data Analyst",  "🔍"),
    ("asuka", "Asuka", "Researcher",    "📚"),
    ("rei",   "Rei",   "Writer",        "📝"),
    ("l",     "L",     "Engineer",      "💻"),
    ("gojo",  "Gojo",  "QA Reviewer",   "👁️"),
    ("tyg",   "tyg",   "Orchestrator",  "✨"),
]

def sqlite_init():
    with sqlite_conn() as conn:
        conn.executescript(SQLITE_SCHEMA)
        for (id_, name, role, emoji) in DEFAULT_AGENTS:
            conn.execute("""
                INSERT OR IGNORE INTO agent_status (id, name, role, emoji, status)
                VALUES (?, ?, ?, ?, 'idle')
            """, (id_, name, role, emoji))
        conn.commit()
    print(f"✅ SQLite schema initialized: {NERV_DB_PATH}")


# ── Supabase helpers ─────────────────────────────────────────

def _sb_headers():
    return {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }

def sb_get(path):
    req = urllib.request.Request(
        f"{SUPABASE_URL}{path}",
        headers={k: v for k, v in _sb_headers().items() if k != "Prefer"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"❌ Supabase GET failed: {e}", file=sys.stderr)
        return None

def sb_post(path, data):
    body = json.dumps(data).encode()
    req = urllib.request.Request(
        f"{SUPABASE_URL}{path}", data=body,
        headers=_sb_headers(), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()

def sb_patch(path, data):
    body = json.dumps(data).encode()
    req = urllib.request.Request(
        f"{SUPABASE_URL}{path}", data=body,
        headers=_sb_headers(), method="PATCH"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# ── Public API ───────────────────────────────────────────────

def task_get(task_id):
    """Returns task dict or None."""
    if USE_SUPABASE:
        rows = sb_get(f"/rest/v1/task_logs?task_id=eq.{task_id}&select=*&limit=1")
        return rows[0] if rows else None
    else:
        with sqlite_conn() as conn:
            row = conn.execute(
                "SELECT * FROM task_logs WHERE task_id=?", (task_id,)
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in conn.execute("SELECT * FROM task_logs LIMIT 0").description]
            return dict(zip(cols, row))

def task_list(status=None, agent=None, limit=100):
    """Returns list of task dicts, ordered by updated_at desc."""
    if USE_SUPABASE:
        qs = f"/rest/v1/task_logs?select=*&order=updated_at.desc&limit={limit}"
        if status:
            qs += f"&status=eq.{status}"
        if agent:
            qs += f"&assigned_to=eq.{agent}"
        return sb_get(qs) or []
    else:
        with sqlite_conn() as conn:
            q = "SELECT * FROM task_logs WHERE 1=1"
            params = []
            if status:
                q += " AND status=?"
                params.append(status)
            if agent:
                q += " AND assigned_to=?"
                params.append(agent)
            q += f" ORDER BY updated_at DESC LIMIT {limit}"
            rows = conn.execute(q, params).fetchall()
            if not rows:
                return []
            cols = [d[0] for d in conn.execute("SELECT * FROM task_logs LIMIT 0").description]
            return [dict(zip(cols, r)) for r in rows]

# Valid state transitions
VALID_TRANSITIONS = {
    "waiting":   {"running", "cancelled"},
    "running":   {"review", "stopped", "cancelled"},
    "review":    {"done", "running", "qafailed"},
    "stopped":   {"running", "cancelled"},
    "done":      set(),
    "cancelled": set(),
    "qafailed":  set(),
    "blocked":   {"waiting", "cancelled"},
    "":          {"waiting", "running"},  # new task
}

def task_new(task_id, agent, title, input_summary, next_step, created_by="tyg"):
    """Insert new task in 'waiting' state."""
    # Concurrency warning: check if agent already has a running task
    running = task_list(status="running", agent=agent)
    if running:
        print(f"⚠️  CONCURRENT_WARN: {agent} already has running task [{running[0]['task_id']}]")
        print(f"   Consider queueing — {task_id} will be created as 'waiting'")

    now = now_iso()
    if USE_SUPABASE:
        code, _ = sb_post("/rest/v1/task_logs", {
            "task_id": task_id, "title": title, "assigned_to": agent,
            "status": "waiting", "input_summary": input_summary,
            "next_step": next_step, "created_by": created_by,
            "updated_at": now
        })
        ok = code in (200, 201)
    else:
        try:
            with sqlite_conn() as conn:
                conn.execute("""
                    INSERT INTO task_logs
                      (task_id, title, assigned_to, status, input_summary, next_step, created_by, updated_at)
                    VALUES (?, ?, ?, 'waiting', ?, ?, ?, ?)
                """, (task_id, title, agent, input_summary, next_step, created_by, now))
                conn.commit()
            ok = True
        except sqlite3.IntegrityError:
            print(f"⚠️  Task {task_id} already exists")
            return False

    if ok:
        print(f"✅ task created: {task_id} → {agent} [waiting]")
    else:
        print(f"❌ task create failed: {task_id}")
    return ok

def task_update(task_id, status, output_summary="", review_round=None, skip_review=False):
    """Update task status with state machine validation."""
    current = task_get(task_id)
    current_status = current["status"] if current else ""

    # State machine validation
    allowed = VALID_TRANSITIONS.get(current_status, set())
    if current_status in ("done", "cancelled", "qafailed"):
        print(f"❌ Illegal transition: {task_id} is in terminal state [{current_status}]")
        return False

    is_running_to_done = (current_status == "running" and status == "done")
    if status not in allowed:
        if is_running_to_done and skip_review:
            pass  # allowed
        else:
            print(f"❌ Illegal transition: {task_id} [{current_status}] → [{status}]")
            print(f"   Allowed: {allowed}")
            return False

    now = now_iso()
    patch = {"status": status, "output_summary": output_summary, "updated_at": now}
    if review_round is not None:
        patch["review_round"] = review_round

    if USE_SUPABASE:
        code, _ = sb_patch(f"/rest/v1/task_logs?task_id=eq.{task_id}", patch)
        ok = code in (200, 204)
    else:
        with sqlite_conn() as conn:
            sets = ", ".join(f"{k}=?" for k in patch)
            vals = list(patch.values()) + [task_id]
            conn.execute(f"UPDATE task_logs SET {sets} WHERE task_id=?", vals)
            conn.commit()
        ok = True

    if ok:
        rr = f" (review_round={review_round})" if review_round is not None else ""
        print(f"✅ task updated: {task_id} → [{status}]{rr}")
    else:
        print(f"❌ task update failed: {task_id} → [{status}]")
    return ok

def task_review_increment(task_id, output_summary=""):
    """Increment review_round and set status back to 'review' (rework submitted)."""
    current = task_get(task_id)
    if not current:
        print(f"❌ Task not found: {task_id}")
        return False
    new_round = (current.get("review_round") or 0) + 1
    return task_update(task_id, "review", output_summary, review_round=new_round)

def agent_get(agent_id):
    """Returns agent dict or None."""
    if USE_SUPABASE:
        rows = sb_get(f"/rest/v1/agent_status?id=eq.{agent_id}&select=*&limit=1")
        return rows[0] if rows else None
    else:
        with sqlite_conn() as conn:
            row = conn.execute(
                "SELECT * FROM agent_status WHERE id=?", (agent_id,)
            ).fetchone()
            if not row:
                return None
            cols = [d[0] for d in conn.execute("SELECT * FROM agent_status LIMIT 0").description]
            return dict(zip(cols, row))

def agent_list():
    """Returns all agents."""
    if USE_SUPABASE:
        return sb_get("/rest/v1/agent_status?select=*") or []
    else:
        with sqlite_conn() as conn:
            rows = conn.execute("SELECT * FROM agent_status").fetchall()
            if not rows:
                return []
            cols = [d[0] for d in conn.execute("SELECT * FROM agent_status LIMIT 0").description]
            return [dict(zip(cols, r)) for r in rows]

def agent_update(agent_id, status, last_task="", log_timeline=True):
    """Update agent status. If going idle, checks for queued tasks (NEXT_TASK)."""
    now = now_iso()

    # Going idle → check queue first
    if status == "idle":
        waiting = task_list(status="waiting", agent=agent_id)
        still_running = task_list(status="running", agent=agent_id)

        if waiting:
            next_task = waiting[0]
            task_update(next_task["task_id"], "running")
            print(f"⏭️  NEXT_TASK task_id={next_task['task_id']} title={next_task.get('title','')}")
            print(f"   Task promoted to running — execute it before calling idle again")
            return True  # Don't actually set idle

        if still_running:
            print(f"⏸️  {agent_id} still has running tasks — keeping busy (skipping idle update)")
            return True

    patch = {"status": status, "last_task": last_task, "last_active": now, "updated_at": now}
    if USE_SUPABASE:
        code, _ = sb_patch(f"/rest/v1/agent_status?id=eq.{agent_id}", patch)
        ok = code in (200, 204)
    else:
        with sqlite_conn() as conn:
            conn.execute("""
                UPDATE agent_status
                SET status=?, last_task=?, last_active=?, updated_at=?
                WHERE id=?
            """, (status, last_task, now, now, agent_id))
            conn.commit()
        ok = True

    if ok and log_timeline and status != "idle":
        _append_timeline(agent_id, last_task)
        print(f"✅ agent updated: {agent_id} → {status}")
    elif ok:
        print(f"✅ agent updated: {agent_id} → {status}")
    return ok

def _append_timeline(agent_id, event):
    now = now_iso()
    if USE_SUPABASE:
        sb_post("/rest/v1/timeline_events", {
            "agent_id": agent_id, "agent_name": agent_id,
            "event": event, "created_at": now
        })
    else:
        with sqlite_conn() as conn:
            conn.execute(
                "INSERT INTO timeline_events (agent_id, agent_name, event, created_at) VALUES (?,?,?,?)",
                (agent_id, agent_id, event, now)
            )
            conn.commit()


# ── CLI entry point ──────────────────────────────────────────

def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return

    cmd = args[0]

    if cmd == "init":
        if USE_SUPABASE:
            print("ℹ️  Supabase backend — init not needed (create tables via Supabase dashboard)")
        else:
            sqlite_init()

    elif cmd == "task":
        sub = args[1] if len(args) > 1 else ""
        if sub == "get":
            t = task_get(args[2])
            print(json.dumps(t, ensure_ascii=False, indent=2) if t else "null")
        elif sub == "list":
            status = None; agent = None
            for i, a in enumerate(args[2:]):
                if a == "--status" and i + 3 < len(args): status = args[i + 3]
                if a == "--agent" and i + 3 < len(args):  agent = args[i + 3]
            print(json.dumps(task_list(status, agent), ensure_ascii=False, indent=2))
        elif sub == "new":
            task_new(args[2], args[3], args[4], args[5] if len(args) > 5 else "", args[6] if len(args) > 6 else "tyg")
        elif sub == "update":
            task_id = args[2]; status = args[3]
            output = args[4] if len(args) > 4 else ""
            review_round = None; skip = False
            for i, a in enumerate(args[5:]):
                if a == "--review-round" and i + 6 < len(args): review_round = int(args[i + 6])
                if a == "--skip-review": skip = True
            task_update(task_id, status, output, review_round, skip)
        elif sub == "review-increment":
            task_review_increment(args[2], args[3] if len(args) > 3 else "")
        else:
            print(f"Unknown task subcommand: {sub}")

    elif cmd == "agent":
        sub = args[1] if len(args) > 1 else ""
        if sub == "get":
            a = agent_get(args[2])
            print(json.dumps(a, ensure_ascii=False, indent=2) if a else "null")
        elif sub == "list":
            print(json.dumps(agent_list(), ensure_ascii=False, indent=2))
        elif sub == "update":
            agent_update(args[2], args[3], args[4] if len(args) > 4 else "")
        else:
            print(f"Unknown agent subcommand: {sub}")

    else:
        print(f"Unknown command: {cmd}")
        print("Commands: init, task, agent")


if __name__ == "__main__":
    main()

# API Reference

The dashboard server (`dashboard/server.py`) exposes a small HTTP API on the same port as the UI (default `7878`).

All POST endpoints accept and return JSON.

---

## GET /api/data

Returns current state of all agents, tasks, and milestones.

**Response:**
```json
{
  "agents": [
    { "id": "kira", "status": "idle", "last_task": "task_001", "updated_at": "..." }
  ],
  "tasks": [
    {
      "task_id": "task_001",
      "title": "Weekly report",
      "status": "done",
      "assigned_to": "kira",
      "next_step": "rei",
      "input_summary": "Pull metrics",
      "output_summary": "Done, 5 metrics found",
      "review_round": 1,
      "created_at": "...",
      "updated_at": "..."
    }
  ],
  "milestones": []
}
```

---

## POST /api/task/new

Create a new task (status: `waiting`). The agent will pick it up automatically when it goes idle, or you can send it the task instruction separately via OpenClaw.

**Body:**
```json
{
  "task_id":      "task_report_20260101",
  "assigned_to":  "kira",
  "title":        "Weekly report",
  "input_summary": "Pull key metrics for this week",
  "next_step":    "rei"
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `task_id` | ✅ | Unique ID — convention: `task_<name>_<date>` |
| `assigned_to` | ✅ | Target agent: `kira / asuka / rei / l / gojo` |
| `title` | ✅ | Short human-readable title |
| `input_summary` | — | Task requirement description |
| `next_step` | — | Who to notify after completion (default: `tyg`) |

**Response `201`:**
```json
{ "ok": true, "task_id": "task_report_20260101" }
```

**Example:**
```bash
curl -s -X POST http://localhost:7878/api/task/new \
  -H "Content-Type: application/json" \
  -d '{
    "task_id": "task_report_001",
    "assigned_to": "kira",
    "title": "Weekly report",
    "input_summary": "Pull this week metrics",
    "next_step": "rei"
  }' | python3 -m json.tool
```

---

## POST /api/task/cancel

Cancel an active task (must not already be `done / qafailed / cancelled`).

**Body:**
```json
{
  "task_id": "task_report_001",
  "reason":  "No longer needed"
}
```

**Response `200`:**
```json
{ "ok": true, "task_id": "task_report_001", "status": "cancelled" }
```

**Error `409`** — task is already in a terminal state.

---

## POST /api/agent/status

Manually set an agent's status. Useful for recovery when an agent crashes mid-task and stays stuck as `busy`.

**Body:**
```json
{
  "agent_id": "kira",
  "status":   "idle",
  "last_task": "task_report_001"
}
```

| `status` | When to use |
|----------|-------------|
| `idle` | Reset a stuck/crashed agent |
| `busy` | Mark agent as occupied (normally set by the agent itself) |
| `offline` | Mark agent as unreachable |

**Response `200`:**
```json
{ "ok": true, "agent_id": "kira", "status": "idle" }
```

---

## Notes

- The cache refreshes automatically every 20 seconds. After a POST, it refreshes immediately.
- There is no authentication on these endpoints — run the dashboard on localhost only, or add a reverse proxy with auth if exposing it.
- To send the actual task *instruction* to an agent (so it starts working), use `dispatch_task.sh` or call `openclaw agent --agent <id> --message "..."` directly. The API only manages the database record.

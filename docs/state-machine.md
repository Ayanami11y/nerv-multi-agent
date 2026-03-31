# State Machines

## Task State Machine

```
                    ┌─────────┐
                    │ waiting │ ◄──────────────────────────┐
                    └────┬────┘                            │
                         │ agent calls                     │
                         │ agent_workflow.py start         │
                         ▼                                 │
                    ┌─────────┐                            │
                    │ running │ ◄──────────────────────┐   │
                    └────┬────┘                        │   │
                         │ agent calls                 │   │ health check
                         │ agent_workflow.py done      │   │ auto-redispatch
                         ▼                             │   │
                    ┌────────┐    Gojo rejects         │   │
                    │ review │ ──────────────────► running (retry=true)
                    └────┬───┘    (up to 3x)
                         │ Gojo approves
                    ┌────┴────┐
                    │  done   │  ← terminal
                    └─────────┘

          ┌─────────┐
          │qafailed │  ← terminal (3 rejections)
          └─────────┘

          ┌───────────┐
          │ cancelled │  ← terminal (orchestrator cancelled)
          └───────────┘

          ┌─────────┐
          │ blocked │  ← terminal (health check escalated, max retries exceeded)
          └─────────┘
```

### Transition Rules

| From | To | Triggered By |
|------|----|-------------|
| (new) | waiting | `dispatch_task.sh` registration |
| waiting | running | `agent_workflow.py start` |
| running | review | `agent_workflow.py done` |
| review | running | `gojo_workflow.py fail` (≤3 rounds) |
| review | done | `gojo_workflow.py pass` |
| review | qafailed | `gojo_workflow.py fail` (>3 rounds) |
| running | done | `agent_workflow.py skip --skip-review` |
| any non-terminal | cancelled | `dispatch_task.sh cancel` |
| running | blocked | health check (max retries exceeded) |
| running | waiting | health check (auto-redispatch reset) |

### `review_round` Counter

- Starts at 1 on first submission
- Incremented by `log-review-increment` when an agent completes rework
- Used to name review task IDs: `review_<task_id>_r<round>`
- When `review_round > 3`, Gojo marks task `qafailed`

---

## Agent State Machine

```
         ┌──────┐
         │ idle │ ◄──────────────────────────┐
         └──┬───┘                            │
            │ task dispatched                │
            │ (agent calls busy)             │ agent_workflow.py done/skip
            ▼                                │ → calls idle
         ┌──────┐                            │
         │ busy │ ─────────────────────────► ┘
         └──┬───┘
            │ health check: silent > 30min
            ▼
         ┌─────────┐
         │ offline │  ← health check marks this
         └─────────┘
               │ manual intervention /
               │ auto-redispatch
               ▼
            (idle or busy again)
```

### Status Descriptions

| Status | Set By | Meaning |
|--------|--------|---------|
| idle | `update_supabase.sh <agent> idle` | Available for new tasks |
| busy | `update_supabase.sh <agent> busy <task_id>` | Currently executing a task |
| offline | health check script | Detected as crashed or unresponsive |
| alert | (reserved) | Anomaly requiring attention |

---

## Review Round Lifecycle

```
Round 1:
  Agent calls done → status=review, review_round=1
  Gojo rejects → status=running (retry=true), agent gets rework request

Round 2:
  Agent calls rework → log-review-increment → review_round=2, status=review
  Gojo rejects again → status=running (retry=true)

Round 3:
  Agent calls rework → review_round=3, status=review
  Gojo rejects → review_round=4 > MAX → status=qafailed, notify user

  OR:
  Gojo approves at any round → status=done, route to next_step
```

---

## Dispatch Queue (NEXT_TASK)

When an agent becomes idle, `update_supabase.sh` automatically checks for queued tasks:

```sql
SELECT task_id, title FROM task_logs
WHERE assigned_to = '<agent>'
  AND status = 'waiting'
ORDER BY created_at ASC
LIMIT 1
```

If a task is found, it outputs:
```
⏭️ NEXT_TASK task_id=<id> title=<title>
```

The agent's SOUL.md instructs it to immediately begin this task — no confirmation needed from the orchestrator. This enables queue-based serial execution without polling.

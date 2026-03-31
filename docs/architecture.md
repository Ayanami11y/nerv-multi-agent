# Architecture Overview

## System Design

NERV is a lightweight orchestration layer on top of [OpenClaw](https://docs.openclaw.ai). It doesn't replace a framework — it's a thin set of conventions (scripts + prompts + a database) that make multi-agent workflows reliable.

```
┌─────────────────────────────────────────────────────┐
│                      User (fy)                       │
└────────────────────────┬────────────────────────────┘
                         │ Instructions
                         ▼
┌─────────────────────────────────────────────────────┐
│                  Orchestrator (tyg)                  │
│  - Decomposes tasks                                  │
│  - Dispatches via dispatch_task.sh                   │
│  - Monitors via heartbeat + health check             │
│  - Receives final results via Gojo                   │
└──┬──────────┬──────────┬───────────┬────────────────┘
   │          │          │           │
   ▼          ▼          ▼           ▼
 Kira       Asuka       Rei          L
(data)    (research)  (writing)   (code)
   │          │          │           │
   └──────────┴────┬─────┘───────────┘
                   │  agent_workflow.py done
                   ▼
┌─────────────────────────────────────────────────────┐
│                    Gojo (QA)                         │
│  - Reviews all task outputs                          │
│  - Pass → routes to next_step                        │
│  - Fail → sends rework request (max 3x)              │
│  - Escalate → qafailed + notify user                 │
└─────────────────────────────────────────────────────┘
```

## State Storage

All state lives in a [Supabase](https://supabase.com) database. The scripts read and write to four tables:

### `task_logs`

| Column | Type | Description |
|--------|------|-------------|
| task_id | text (PK) | Unique task identifier |
| title | text | Short task title |
| assigned_to | text | Agent name |
| status | text | waiting/running/review/done/qafailed/blocked/cancelled |
| input_summary | text | Original task description |
| output_summary | text | Final output summary |
| next_step | text | Routing after completion |
| review_round | int | Current review round (increments on rework) |
| created_at | timestamptz | |
| updated_at | timestamptz | |

### `agent_status`

| Column | Type | Description |
|--------|------|-------------|
| id | text (PK) | Agent name |
| name | text | Display name |
| status | text | idle/busy/offline/alert |
| last_task | text | Last task ID this agent worked on |
| updated_at | timestamptz | |

### Health Check Storage

The health check script uses local files (in `RETRY_DIR`) to track auto-redispatch counts and cooldowns per task. This avoids database writes for transient state.

## Message Routing

Agents communicate via OpenClaw's `sessions_send` mechanism. The flow:

1. **Orchestrator → Agent**: `openclaw agent --agent <name> --message "<instruction>"`
2. **Agent → Gojo**: `sessions_send(sessionKey="agent:gojo:main", message="【Review Request】...")`
3. **Gojo → Agent (rework)**: `sessions_send(sessionKey="agent:<name>:main", message="【Rework Request】...")`
4. **Gojo → Orchestrator**: Automatic via `gateway_dx_send` when `next_step=tyg`
5. **Gojo → Next Agent**: `sessions_send` when `next_step=<agent>`

## The QA Gate

Every task goes through Gojo before being marked `done`. This is intentional:

- Catches incomplete or wrong outputs before they reach the user
- Creates a natural checkpoint to validate links, data accuracy, and quality
- Provides a retry mechanism (up to 3 rework cycles) before escalating

The `--skip-review` flag exists for internal/config tasks where QA doesn't make sense (e.g., "update this config file"). It must be explicitly authorized in the task instruction.

## Health Monitoring

The health check runs on a cron schedule and detects silent agents:

```
< 10 min:  ✅ Healthy
10-15 min: ⚠️  Warning alert
15-30 min: 🔍 Ask agent "are you there?"
> 30 min:  🔴 Mark offline, auto-redispatch (up to 2x), then escalate
```

Auto-redispatch works by:
1. Sending `/new` to force a fresh session
2. Resetting task status to `waiting`
3. Re-sending the original task instruction with a "this is attempt #N" header

## Session Files as Heartbeat

The health check uses the modification time of the agent's latest `.jsonl` session file as a proxy for "last activity." This is more reliable than polling the agent directly because:
- It's read-only (no side effects)
- It captures actual LLM activity, not just "is the process alive"
- It works even when the agent is mid-turn (file gets written as the turn progresses)

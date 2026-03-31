# NERV — Multi-Agent Orchestration Framework

A lightweight multi-agent system built on [OpenClaw](https://docs.openclaw.ai), featuring task dispatch, QA review, health monitoring, and persona-driven agents.

## What's This

NERV is a personal multi-agent team that runs inside OpenClaw. Each agent has a distinct persona and specialization. The orchestrator (`tyg`) dispatches tasks, agents execute them, and a QA agent (`Gojo`) reviews all outputs before marking tasks done.

```
tyg (orchestrator)
├── Kira   — data analysis, query execution, charts
├── Asuka  — research, document collection, knowledge base
├── Rei    — writing, document output, content review
├── L      — code architecture, technical design
└── Gojo   — QA review, quality gatekeeper
```

## Core Concepts

### Task Lifecycle

```
waiting → running → review → done
                  ↓ (reject, up to 3x)
               running (retry=true)
                  ↓ (3 failures)
              qafailed
```

All state transitions are validated. Tasks flow through a review gate (Gojo) before being marked `done`. Internal/config tasks can skip review with `--skip-review`.

### Agent Status

Each agent has a status tracked in a database:

| Status  | Meaning                          |
|---------|----------------------------------|
| idle    | Available, waiting for tasks     |
| busy    | Currently executing a task       |
| offline | Detected as crashed/unresponsive |
| alert   | Anomaly detected                 |

### Dispatch Flow

```bash
dispatch_task.sh <agent> <task_id> "<title>" "<input_summary>" "<next_step>" "<message>"
```

1. Registers the task in the database (`waiting`)
2. Sends the task message to the agent via OpenClaw
3. Agent calls `agent_workflow.py start` when it begins
4. On completion, agent calls `agent_workflow.py done` → triggers Gojo review
5. Gojo approves → routes to `next_step` (another agent or `tyg` for final report)

## Files

```
scripts/
  dispatch_task.sh        — Dispatch tasks to agents
  agent_workflow.py       — Agent-side workflow (start/done/rework/skip)
  update_supabase.sh      — Database state management + agent status
  agent_health_check.sh   — Health monitoring with auto-redispatch

prompts/
  tyg/
    SOUL.md               — Orchestrator persona + protocols
  agents/
    kira.md               — Data analyst persona
    asuka.md              — Researcher persona
    rei.md                — Writer persona
    l.md                  — Engineer persona
    gojo.md               — QA reviewer persona

docs/
  architecture.md         — System design overview
  state-machine.md        — Task & agent state machines
  setup.md                — How to set this up yourself

examples/
  dispatch-example.sh     — Example task dispatch
  pipeline-example.md     — Multi-agent pipeline walkthrough
```

## Requirements

- [OpenClaw](https://docs.openclaw.ai) with multiple named agents configured
- A [Supabase](https://supabase.com) project (free tier works fine)
- Environment variables: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `GATEWAY_URL`, `GATEWAY_TOKEN`

## Setup

See [docs/setup.md](docs/setup.md) for full instructions including database schema, agent config, and first task walkthrough.

## Philosophy

- **Persona matters**: Agents with distinct personalities behave more consistently.
- **QA as a gate, not a formality**: Every task goes through Gojo before reaching the user.
- **Health monitoring closes the loop**: Auto-detects hung agents and redispatches.
- **Database is source of truth**: State is written before action (WAL protocol).

## License

MIT

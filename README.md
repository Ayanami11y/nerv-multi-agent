# NERV — Multi-Agent Orchestration Framework

> *"God's in his heaven. All's right with the world."*

A lightweight, plug-and-play multi-agent framework built on [OpenClaw](https://docs.openclaw.ai). Persona-driven agents, a QA review gate, automatic health monitoring, and a real-time dashboard — all backed by SQLite out of the box (no external services required).

---

## What it looks like

```
┌─────────────────────────────────────────────────────┐
│                 tyg (orchestrator)                   │
└──┬──────────┬──────────┬───────────┬────────────────┘
   │          │          │           │
 Kira       Asuka       Rei          L
(data)    (research)  (writing)   (code)
   │          │          │           │
   └──────────┴────┬─────┴───────────┘
                   │  every task goes through
                   ▼
              Gojo (QA reviewer)
                   │ pass
                   ▼
           notify user ✅
```

Five specialized agents, one QA gate. Every task result is reviewed before reaching you.

---

## Quickstart

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
bash setup.sh
```

That's it. `setup.sh` handles Python check, `.env` creation, and database init. Then:

```bash
source .env
python3 dashboard/server.py
# → Dashboard at http://localhost:7878
```

Default backend is **SQLite** — zero external dependencies. Switch to Supabase anytime by setting `SUPABASE_URL` + `SUPABASE_ANON_KEY` in `.env`.

---

## The Agents

| Agent | Role | Specialty |
|-------|------|-----------|
| **Kira** | Data Analyst | SQL queries, metrics, log analysis, charts |
| **Asuka** | Researcher | Web/internal research, competitive analysis, doc collection |
| **Rei** | Writer | Document writing, wiki publishing, content review |
| **L** | Engineer | Architecture, code, technical design, security audit |
| **Gojo** | QA Reviewer | Reviews all outputs — pass, reject, or escalate |
| **tyg** | Orchestrator | Decomposes tasks, dispatches, monitors, receives results |

Each agent has a SOUL.md in `prompts/agents/` — load it as the system prompt in OpenClaw.

---

## Task Lifecycle

```
dispatch_task.sh
      │
      ▼
  [waiting] ──► [running] ──► [review] ──► [done] ✅
                                │
                        Gojo rejects (≤3x)
                                │
                           [running] (retry=true)
                                │
                        Gojo rejects (4th time)
                                │
                          [qafailed] 🚨
```

State transitions are validated. Tasks can also be `cancelled` (orchestrator) or `blocked` (health check escalation).

---

## How to dispatch a task

```bash
source .env

bash scripts/dispatch_task.sh \
  kira \
  "task_analysis_001" \
  "Weekly metrics report" \
  "Pull last 7 days of key metrics and summarize trends" \
  "rei" \
  "【Task】task_id: task_analysis_001.
1) python3 agent_workflow.py start kira task_analysis_001 'metrics report'
2) Query metrics for the last 7 days
3) Write summary to ./results/task_analysis_001.md
4) python3 agent_workflow.py done kira task_analysis_001 '<summary>' 'rei' 'Metrics report' 'weekly metrics'"
```

When Kira finishes, Gojo reviews the output. If it passes, Gojo automatically forwards it to Rei (the `next_step`). When Rei finishes writing and Gojo approves, you get notified.

---

## Health Monitoring

```bash
bash scripts/agent_health_check.sh         # check all agents
bash scripts/agent_health_check.sh rei     # check one agent
bash scripts/agent_health_check.sh --dry-run
```

Three-tier thresholds:

| Silence | Action |
|---------|--------|
| 10 min | ⚠️ Warning alert |
| 15 min | 🔍 Ask agent "are you there?" |
| 30 min | 🔴 Mark offline, auto-redispatch (up to 2×), then escalate |

Set up as a cron job for continuous monitoring:
```bash
*/5 * * * * bash /path/to/nerv/scripts/agent_health_check.sh
```

---

## Backend

### SQLite (default)

Zero config. Database lives at `nerv.db` next to your scripts.

```bash
python3 scripts/db.py init    # create tables + default agents
python3 scripts/db.py agent list
python3 scripts/db.py task list --status running
```

### Supabase (cloud/multi-machine)

Set in `.env`:
```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-anon-key
```

See `docs/setup.md` for the `CREATE TABLE` SQL.

The same `db.py` / `db.sh` code works with both backends — no other changes needed.

---

## Dashboard

The dashboard (`dashboard/server.py`) is a self-contained Python HTTP server — no Node, no npm, no build step.

```bash
source .env
python3 dashboard/server.py
```

Shows live agent status, task board, review rounds, and timeline. Auto-refreshes every 30 seconds.

Port defaults to `7878`, override with `NERV_PORT=8080`.

---

## Repository Layout

```
nerv-multi-agent/
├── setup.sh                    ← one-shot setup
├── .env.example                ← config template
│
├── scripts/
│   ├── db.py                   ← data access layer (SQLite + Supabase)
│   ├── db.sh                   ← shell wrapper for db.py
│   ├── dispatch_task.sh        ← dispatch tasks to agents
│   ├── agent_workflow.py       ← agent lifecycle (start/done/rework/skip)
│   ├── gojo_workflow.py        ← QA reviewer lifecycle (start/pass/fail)
│   └── agent_health_check.sh  ← health monitoring + auto-redispatch
│
├── dashboard/
│   └── server.py               ← real-time dashboard (pure Python, ~1100 lines)
│
├── prompts/
│   ├── tyg/SOUL.md             ← orchestrator system prompt
│   └── agents/
│       ├── kira.md
│       ├── asuka.md
│       ├── rei.md
│       ├── l.md
│       └── gojo.md
│
├── docs/
│   ├── architecture.md         ← system design
│   ├── state-machine.md        ← state transition diagrams
│   └── setup.md                ← detailed setup guide
│
└── examples/
    └── pipeline-example.md     ← research → write pipeline walkthrough
```

---

## Requirements

- [OpenClaw](https://docs.openclaw.ai) with named agents configured
- Python 3.8+
- Bash
- SQLite (built into Python) **or** a Supabase project

No npm. No Docker. No build step.

---

## Key Design Decisions

**Personas over raw LLMs.** Agents with distinct identities (SOUL.md files) behave more consistently and stay in role across long tasks.

**QA as a hard gate.** Nothing reaches the user without passing Gojo. This catches incomplete outputs, broken links, and quality issues before they become your problem.

**Database is source of truth.** All state is written before action (WAL protocol). Context window truncation can't corrupt the workflow.

**SQLite first.** Most multi-agent setups require cloud infra before you can run "hello world." SQLite removes that barrier — switch to Supabase when you actually need multi-machine sync.

**Health monitoring closes the loop.** LLM sessions occasionally crash or hang. Auto-detection and redispatch means the pipeline recovers without manual intervention.

---

## License

MIT

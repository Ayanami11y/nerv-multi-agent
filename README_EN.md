# NERV — Multi-Agent Orchestration for OpenClaw

> Build your personal AI team with your favorite anime characters.

[![OpenClaw Required](https://img.shields.io/badge/OpenClaw-Required-blue?style=flat-square)](https://openclaw.ai)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Agents](https://img.shields.io/badge/Agents-6_Specialized-8B5CF6?style=flat-square)]()
[![Dashboard](https://img.shields.io/badge/Dashboard-Real--time-F59E0B?style=flat-square)]()
[![Backend](https://img.shields.io/badge/Backend-SQLite_%2F_Supabase-EC4899?style=flat-square)]()
[![License](https://img.shields.io/badge/License-MIT-22C55E?style=flat-square)]()

[🚀 Quickstart](#-quickstart) · [🏗 Architecture](#-architecture) · [👥 The Team](#-the-team) · [📋 Dashboard](#-dashboard) · [📚 Docs](docs/) · [中文](README.md) · [日本語](README_JA.md)

---

Most multi-agent frameworks have the same problem: **you can't trust the output**. Agents complete tasks and hand them off with no quality check. When something's wrong, you don't know where it went wrong.

NERV's approach: **every task result must pass a dedicated QA agent (Gojo) before it's considered done.** If Gojo rejects it, the task goes back for rework — up to three rounds. If it fails three times, you get notified and decide what to do next. Combined with health monitoring and auto-redispatch, the pipeline recovers automatically even if a session crashes mid-task.

Six roles. You give them names and personalities. They do the work.

---

## 🚀 Quickstart

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
chmod +x install.sh && ./install.sh
```

`install.sh` automatically:
- ✅ Checks for Python 3.8+
- ✅ Creates `.env` from template
- ✅ Initializes SQLite database with default agents
- ✅ Prints OpenClaw agent configuration guide
- ✅ Runs smoke test

Start the dashboard:

```bash
source .env
python3 dashboard/server.py
# → http://localhost:7878
```

---

## 🏗 Architecture

```
                        ┌──────────────────┐
                        │      You          │
                        └────────┬─────────┘
                                 │ instructions
                                 ▼
                        ┌──────────────────┐
                        │  tyg · Orchestrator│
                        │ decompose·dispatch │
                        └──┬───┬────┬───┬──┘
                           │   │    │   │
              ┌────────────┘   │    │   └────────────┐
              ▼                ▼    ▼                 ▼
        ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐
        │  Kira    │  │  Asuka   │  │   Rei    │  │    L     │
        │data·query│  │ research │  │ writing  │  │code·arch │
        └────┬─────┘  └────┬─────┘  └────┬─────┘  └────┬─────┘
             └──────────────┴──────────────┴──────────────┘
                                    │
                      agent_workflow.py done
                                    ▼
                        ┌──────────────────┐
                        │  Gojo · QA Gate  │
                        │ pass → route/notify│
                        │ reject → rework(≤3)│
                        │ fail → escalate   │
                        └──────────────────┘
```

### Task State Machine

```
waiting ──► running ──► review ──► done ✅
                           │
                   Gojo rejects (≤3 rounds)
                           │
                        running (retry)
                           │
                   Gojo rejects (4th round)
                           │
                        qafailed 🚨
```

Additional states: `cancelled` (orchestrator stopped it) · `blocked` (health check gave up)

All transitions are validated by `db.py`. Illegal jumps are rejected.

---

## 👥 The Team

| Agent | Role | Personality |
|-------|------|-------------|
| **Kira** | Data Analyst | Cold, precise. Every number must have a source. |
| **Asuka** | Researcher | Brash but thorough. Never leaves a task unfinished. |
| **Rei** | Writer | Quiet, zero waste. All external documents go through Rei. |
| **L** | Engineer | Calm, cuts to the core. No code before design is approved. |
| **Gojo** | QA Reviewer | Confident, high-standard. "Sorry, this isn't good enough. Redo it." |
| **tyg** | Orchestrator | You, or an agent acting on your behalf. |

Each agent has a `SOUL.md` in `prompts/agents/`. Load it as the System Prompt in OpenClaw.
The persona isn't decoration — it creates consistent behavior across long tasks and context resets.

---

## 📋 Dashboard

Pure Python, no Node/npm/build step. Run it anywhere Python runs.

**Features:**
- Task board: columns by status, search and filter
- Agent status cards: real-time idle / busy / offline
- Review round tracking: how many QA cycles each task took
- Timeline: complete task flow history
- Auto-refresh every 30 seconds
- **＋ DISPATCH button**: click to open a form and register a new task directly from the UI

```bash
source .env
NERV_PORT=8080 python3 dashboard/server.py
```

### HTTP API

The dashboard also exposes a REST API on the same port:

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/data` | Get all agents + tasks + milestones |
| `POST` | `/api/task/new` | Register a new task (status: waiting) |
| `POST` | `/api/task/cancel` | Cancel a task |
| `POST` | `/api/agent/status` | Manually reset agent status (recover a stuck agent) |

```bash
curl -s -X POST http://localhost:7878/api/task/new \
  -H "Content-Type: application/json" \
  -d '{"task_id":"task_001","assigned_to":"kira","title":"Weekly report","next_step":"rei"}'
```

Full reference: [docs/api.md](docs/api.md)

> ⚠️ `POST /api/task/new` only writes to the database. The agent still needs to receive the actual instruction to start — use `dispatch_task.sh` which does both in one step.

---

## 🔧 Core Scripts

### Dispatch a task

```bash
bash scripts/dispatch_task.sh \
  kira \                           # target agent
  "task_report_001" \              # task ID
  "Weekly report" \                # title
  "Pull key metrics for the week" \ # requirement
  "rei" \                          # next step after completion
  "【Task】task_id: task_report_001.
1) python3 agent_workflow.py start kira task_report_001 'weekly report'
2) Query metrics
3) python3 agent_workflow.py done kira task_report_001 '<output>' 'rei' 'Weekly report' 'pull metrics'"
```

### Agent execution template

```bash
# Start task
python3 agent_workflow.py start kira task_report_001 "weekly report"

# Complete task (submit to Gojo for review)
python3 agent_workflow.py done kira task_report_001 "output summary" "rei" "title" "requirement"

# After receiving rework request
python3 agent_workflow.py rework kira task_report_001 "what was fixed"

# Internal tasks only (skip review — must be explicitly authorized)
python3 agent_workflow.py skip kira task_report_001 "done"
```

### Health monitoring

```bash
bash scripts/agent_health_check.sh             # check all agents
bash scripts/agent_health_check.sh rei         # check one agent
bash scripts/agent_health_check.sh --dry-run   # preview only
```

Three-tier thresholds:

| Silence | Action |
|---------|--------|
| 10 min | ⚠️ Warning alert |
| 15 min | 🔍 Ask agent "are you there?" |
| 30 min | 🔴 Mark offline, auto-redispatch (up to 2×), then escalate |

Cron for continuous monitoring:
```bash
*/5 * * * * bash /path/to/nerv/scripts/agent_health_check.sh
```

---

## 🗄 Database Backend

### SQLite (default, zero-config)

Works out of the box. Database at `scripts/nerv.db`.

```bash
python3 scripts/db.py init
python3 scripts/db.py agent list
python3 scripts/db.py task list --status running
```

### Supabase (multi-machine)

Set in `.env`:
```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-anon-key
```

Same code, automatic backend switch. See [docs/setup.md](docs/setup.md) for CREATE TABLE SQL.

---

## 📁 Repository Layout

```
nerv-multi-agent/
├── install.sh                   ← one-shot install
├── .env.example                 ← config template
├── scripts/
│   ├── db.py                    ← data access (SQLite / Supabase)
│   ├── db.sh                    ← shell wrapper
│   ├── dispatch_task.sh         ← task dispatch
│   ├── agent_workflow.py        ← agent lifecycle
│   ├── gojo_workflow.py         ← QA lifecycle
│   └── agent_health_check.sh   ← health monitoring
├── dashboard/
│   └── server.py                ← real-time dashboard (pure Python)
├── prompts/
│   ├── tyg/SOUL.md
│   └── agents/{kira,asuka,rei,l,gojo}.md
├── docs/
│   ├── getting-started.md
│   ├── architecture.md
│   ├── state-machine.md
│   └── setup.md
└── examples/
    └── pipeline-example.md
```

---

## Requirements

- [OpenClaw](https://openclaw.ai) with named agents configured
- Python 3.8+
- Bash
- SQLite (Python stdlib) **or** Supabase

No npm. No Docker. No build step.

---

## License

MIT

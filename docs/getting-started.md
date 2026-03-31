# Getting Started

## Prerequisites

- [OpenClaw](https://openclaw.ai) installed and running (`openclaw status` should show OK)
- Python 3.8+
- Bash (macOS / Linux)

---

## Step 1: Clone and install

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
chmod +x install.sh && ./install.sh
```

The installer will:
1. Check Python version
2. Create `.env` (you'll be prompted for your backend choice)
3. Initialize the database
4. Print next steps

---

## Step 2: Configure OpenClaw agents

NERV needs 6 named agents in your OpenClaw config. Open `~/.openclaw/openclaw.json` and add to `agents.list`:

```json
"agents": {
  "list": [
    { "id": "kira",  "workspace": "~/.openclaw/agents/kira"  },
    { "id": "asuka", "workspace": "~/.openclaw/agents/asuka" },
    { "id": "rei",   "workspace": "~/.openclaw/agents/rei"   },
    { "id": "l",     "workspace": "~/.openclaw/agents/l"     },
    { "id": "gojo",  "workspace": "~/.openclaw/agents/gojo"  }
  ]
}
```

Also ensure agent sessions are mutually visible:

```json
"tools": {
  "sessions": { "visibility": "all" }
}
```

Restart gateway after editing: `openclaw gateway restart`

---

## Step 3: Load agent prompts

For each agent, create a workspace and load its SOUL.md as the system prompt:

```bash
mkdir -p ~/.openclaw/agents/{kira,asuka,rei,l,gojo}

# Copy prompts to each workspace
cp prompts/agents/kira.md  ~/.openclaw/agents/kira/SOUL.md
cp prompts/agents/asuka.md ~/.openclaw/agents/asuka/SOUL.md
cp prompts/agents/rei.md   ~/.openclaw/agents/rei/SOUL.md
cp prompts/agents/l.md     ~/.openclaw/agents/l/SOUL.md
cp prompts/agents/gojo.md  ~/.openclaw/agents/gojo/SOUL.md
```

Then configure each agent to use its SOUL.md as the system prompt via OpenClaw's agent settings.

---

## Step 4: Configure .env

Edit `.env` with your actual values:

```bash
# Required for health monitoring notifications
NOTIFY_TARGET=your-im-user-id

# Required for agent dispatch
GATEWAY_TOKEN=your-openclaw-gateway-token

# Path to OpenClaw agent session files (for health check)
SESSION_BASE_DIR=~/.openclaw/agents
```

---

## Step 5: Start the dashboard

```bash
source .env
python3 dashboard/server.py
```

Open http://localhost:7878. You should see 6 agents all showing `idle`.

---

## Step 6: Run your first task

```bash
source .env
bash scripts/dispatch_task.sh \
  kira \
  "task_first_001" \
  "First task" \
  "Write a brief intro about yourself" \
  "tyg" \
  "【Task】task_id: task_first_001.
1) python3 /path/to/nerv/scripts/agent_workflow.py start kira task_first_001 'first task'
2) Write a 3-sentence intro about yourself (Kira the data analyst)
3) python3 /path/to/nerv/scripts/agent_workflow.py done kira task_first_001 '<your intro>' 'tyg' 'First task' 'write intro'"
```

Watch the dashboard — you should see the task move from `waiting` → `running` → `review` → `done`.

---

## Troubleshooting

**Agent doesn't receive the task**
- Check `openclaw agent --agent kira --message "hello" --timeout 10`
- Verify agent ID in `openclaw.json` matches exactly

**`sessions_send` between agents fails**
- Check `tools.sessions.visibility` is set to `"all"` in `openclaw.json`
- Restart gateway after config changes

**Database errors**
- Run `python3 scripts/db.py init` again
- Check `NERV_DB_PATH` in `.env` points to a writable location

**Gojo never receives the review request**
- The `[LLM_SESSIONS_SEND]` marker in `agent_workflow.py done` output must be acted on by the calling agent's LLM
- Ensure Gojo's SOUL.md is loaded and the agent is running
- Check Gojo's agent status: `python3 scripts/db.py agent get gojo`

---

## Next steps

- Read [architecture.md](architecture.md) to understand the full system design
- Read [state-machine.md](state-machine.md) for all valid state transitions
- Check [../examples/pipeline-example.md](../examples/pipeline-example.md) for a multi-agent pipeline walkthrough

# Setup Guide

## Prerequisites

- [OpenClaw](https://docs.openclaw.ai) installed and running
- Multiple named agents configured in OpenClaw (e.g., kira, asuka, rei, l, gojo)
- A [Supabase](https://supabase.com) project (free tier works)
- Basic shell + Python 3.8+ environment

---

## 1. Database Setup (Supabase)

Create the following tables in your Supabase project (SQL editor):

```sql
-- Task tracking
CREATE TABLE task_logs (
  task_id        TEXT PRIMARY KEY,
  title          TEXT NOT NULL DEFAULT '',
  assigned_to    TEXT NOT NULL DEFAULT '',
  status         TEXT NOT NULL DEFAULT 'waiting',
  input_summary  TEXT NOT NULL DEFAULT '',
  output_summary TEXT NOT NULL DEFAULT '',
  next_step      TEXT NOT NULL DEFAULT 'tyg',
  review_round   INTEGER NOT NULL DEFAULT 0,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Agent status tracking
CREATE TABLE agent_status (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL DEFAULT '',
  role        TEXT NOT NULL DEFAULT '',
  emoji       TEXT NOT NULL DEFAULT '',
  status      TEXT NOT NULL DEFAULT 'idle',
  last_task   TEXT NOT NULL DEFAULT '',
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Insert your agents
INSERT INTO agent_status (id, name, role, emoji, status) VALUES
  ('kira',  'Kira',  'Data Analyst',   '🔍', 'idle'),
  ('asuka', 'Asuka', 'Researcher',     '📚', 'idle'),
  ('rei',   'Rei',   'Writer',         '📝', 'idle'),
  ('l',     'L',     'Engineer',       '💻', 'idle'),
  ('gojo',  'Gojo',  'QA Reviewer',    '👁️', 'idle');
```

Disable Row Level Security (RLS) on both tables for simplicity, or configure appropriate policies.

---

## 2. Environment Variables

Add to your shell profile (`.bashrc`, `.zshrc`, etc.) or set in your OpenClaw agent environment:

```bash
export SUPABASE_URL="https://your-project.supabase.co"
export SUPABASE_ANON_KEY="your-anon-key"
export GATEWAY_URL="http://localhost:18789"   # OpenClaw gateway
export GATEWAY_TOKEN="your-gateway-token"
export GOJO_SESSION_KEY="agent:gojo:main"
export NOTIFY_TARGET="your-user-id-or-channel"  # IM target for alerts
export SESSION_BASE_DIR="/path/to/.openclaw/agents"  # Agent session files base
```

---

## 3. Script Setup

Clone or copy the scripts to a permanent location:

```bash
git clone https://github.com/yourusername/nerv-multi-agent.git ~/.nerv
cd ~/.nerv/scripts
chmod +x dispatch_task.sh agent_health_check.sh
```

The `agent_workflow.py` script will read env vars at runtime — no hardcoded values needed.

---

## 4. OpenClaw Agent Configuration

Each agent needs to be configured in OpenClaw with:
- A unique agent ID (matching the names in `agent_status` table)
- A system prompt based on the corresponding `prompts/agents/*.md` file
- Access to the scripts directory (so they can call `agent_workflow.py`)

Refer to [OpenClaw documentation](https://docs.openclaw.ai) for agent configuration details.

---

## 5. Configure update_supabase.sh

The `update_supabase.sh` script handles all database writes. Update it with your Supabase credentials, or make it read from environment variables:

```bash
# At the top of update_supabase.sh
SUPABASE_URL="${SUPABASE_URL:?not set}"
SUPABASE_ANON_KEY="${SUPABASE_ANON_KEY:?not set}"
```

---

## 6. Health Check Cron

Add a cron job to run health checks periodically:

```bash
# Check every 5 minutes
*/5 * * * * bash /path/to/nerv/scripts/agent_health_check.sh >> /var/log/nerv_health.log 2>&1
```

Or use OpenClaw's built-in cron support.

---

## 7. First Task Walkthrough

```bash
# 1. Dispatch a simple task to Kira
bash scripts/dispatch_task.sh \
  kira \
  "task_test_001" \
  "Test task" \
  "Analyze the number 42 and explain why it is interesting" \
  "tyg" \
  "【Task】task_id: task_test_001.
Steps:
1) python3 agent_workflow.py start kira task_test_001 'test'
2) Write a brief analysis of the number 42
3) python3 agent_workflow.py done kira task_test_001 '<your output>' 'tyg' 'Test task' 'analyze 42'"

# 2. Check task status
curl -s \
  -H "apikey: $SUPABASE_ANON_KEY" \
  -H "Authorization: Bearer $SUPABASE_ANON_KEY" \
  "$SUPABASE_URL/rest/v1/task_logs?task_id=eq.task_test_001&select=*" | python3 -m json.tool

# 3. Check agent status
curl -s \
  -H "apikey: $SUPABASE_ANON_KEY" \
  -H "Authorization: Bearer $SUPABASE_ANON_KEY" \
  "$SUPABASE_URL/rest/v1/agent_status?select=*" | python3 -m json.tool
```

---

## 8. Adapting the Prompts

The prompts in `prompts/agents/` are generic. You'll want to customize:

1. **Tool references**: Replace the placeholder tool mentions with your actual tools
2. **Team names**: Replace kira/asuka/rei/l/gojo with your own agent names if different
3. **Domain knowledge**: Add any domain-specific context your agents need
4. **Script paths**: Update `/path/to/agent_workflow.py` to the actual path in your environment

The key structural elements to keep:
- The `start`/`done`/`rework` calling convention
- The `[LLM_SESSIONS_SEND]` handling rule
- The `next_step` immutability rule
- The `NEXT_TASK` queue handling rule

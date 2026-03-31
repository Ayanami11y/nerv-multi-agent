# NERV — Multi-Agent Orchestration on OpenClaw

> A production-tested framework for running a personal AI team inside [OpenClaw](https://docs.openclaw.ai).

**English** · [中文](#中文) · [日本語](#日本語)

---

## What is this?

NERV is an orchestration layer for running multiple cooperating AI agents inside OpenClaw. It answers one question: **how do you get several LLM agents to reliably collaborate on real tasks without losing messages, skipping quality checks, or hanging forever?**

The core ideas come from studying how Tang Dynasty China coordinated government decisions through the [Three Departments and Six Ministries](https://en.wikipedia.org/wiki/Three_Departments_and_Six_Ministries) system — a hierarchy where every edict had to pass through drafting (中书省), review (门下省), and execution (尚书省) before reaching the ministries. We applied the same principle: every task result passes through a mandatory QA gate before reaching the user.

This repo contains:
- **The scripts** that drive task lifecycle, QA review, health monitoring, and agent status
- **The prompts** (SOUL.md files) that give each agent its persona and protocol
- **A dashboard** (pure Python, ~1100 lines) for watching tasks in real time
- **SQLite by default** — clone, run `bash setup.sh`, and you're up

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│                    User (you)                            │
└─────────────────────────┬────────────────────────────────┘
                          │ instructions
                          ▼
┌──────────────────────────────────────────────────────────┐
│               tyg — Orchestrator                         │
│  Decomposes tasks · Dispatches · Monitors · Receives     │
└──┬───────────┬──────────┬────────────┬───────────────────┘
   │           │          │            │
   ▼           ▼          ▼            ▼
 Kira        Asuka       Rei           L
(data)     (research)  (writing)    (code)
   │           │          │            │
   └───────────┴──────────┴────────────┘
                          │
              agent_workflow.py done
                          │
                          ▼
┌──────────────────────────────────────────────────────────┐
│               Gojo — QA Reviewer                         │
│  Reviews every result before it reaches the user         │
│  Pass → routes to next agent or notifies user            │
│  Reject (≤3×) → sends rework request back               │
│  Reject (>3×) → escalates as qafailed                    │
└──────────────────────────────────────────────────────────┘
```

**Why the QA gate matters:** Without it, tasks complete silently with wrong data, broken links, or half-finished content. Gojo catches these before they reach you.

---

## Task State Machine

```
[waiting] ──► [running] ──► [review] ──► [done] ✅
                                │
                      Gojo rejects (round ≤ 3)
                                │
                           [running] (retry=true)
                                │
                      Gojo rejects (round 4)
                                │
                          [qafailed] 🚨
```

Additional terminal states: `cancelled` (orchestrator stopped it), `blocked` (health check gave up redispatching).

All transitions are validated by `db.py`. Illegal jumps are rejected.

---

## Quickstart

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
bash setup.sh
```

`setup.sh` will:
1. Check for Python 3.8+
2. Create `.env` from `.env.example`
3. Initialize SQLite database with default agents
4. Run a smoke test

Then start the dashboard:

```bash
source .env
python3 dashboard/server.py
# → http://localhost:7878
```

Dispatch your first task:

```bash
source .env
bash scripts/dispatch_task.sh \
  kira \
  "task_hello_001" \
  "Test task" \
  "Analyze something interesting" \
  "tyg" \
  "【Task】task_id: task_hello_001.
1) python3 agent_workflow.py start kira task_hello_001 'test'
2) Do the work
3) python3 agent_workflow.py done kira task_hello_001 '<output>' 'tyg' 'Test' 'analyze something'"
```

---

## The Agents

| Agent | Role | Personality |
|-------|------|-------------|
| **Kira** | Data analyst | Cold, precise. Every number must be sourced. |
| **Asuka** | Researcher | Brash but thorough. Never leaves a task incomplete. |
| **Rei** | Writer | Quiet, zero waste. All external documents go through Rei. |
| **L** | Engineer | Calm, cuts to the core. No code before design is approved. |
| **Gojo** | QA reviewer | Confident, high standard. "Sorry, this isn't good enough." |
| **tyg** | Orchestrator | You. Or an agent acting as you. |

Each agent has a `SOUL.md` in `prompts/agents/`. Load it as the system prompt in OpenClaw. The persona isn't decoration — it creates consistent behavior across long tasks and context resets.

---

## Key Design Decisions

### 1. Database as WAL (Write-Ahead Log)

Every state change is written to the database *before* the next action. Context window truncation, session crashes, and provider aborts can't corrupt the workflow — the database always reflects ground truth.

### 2. Agent Status as Concurrency Control

```
busy  → task queued as waiting, dispatched when agent goes idle
idle  → db.py checks for waiting tasks → auto-promotes to running (NEXT_TASK)
```

No polling loop. No orchestrator watching for completion. The agent's idle transition *is* the scheduling event.

### 3. Sessions_send is the Message Bus

Agents communicate via OpenClaw's `sessions_send`. When `agent_workflow.py done` needs to notify the QA reviewer, it outputs a `[LLM_SESSIONS_SEND]` marker that the agent's SOUL.md instructs it to immediately act on. This is the only "unreliable" part of the system — see health monitoring for the recovery path.

### 4. The QA Gate is Mandatory (with an escape hatch)

Every task goes through Gojo. The only exception is `--skip-review` for internal tasks (config updates, test runs) where QA doesn't make sense. This must be explicitly authorized in the task instruction.

### 5. Health Monitoring as the Recovery Layer

```
10 min silent → ⚠️  warning alert
15 min silent → 🔍  ask agent "are you there?"
30 min silent → 🔴  mark offline, auto-redispatch (up to 2×), then escalate
```

Detected via session `.jsonl` file mtime — more reliable than polling the agent directly.

---

## Comparison with edict's Three Departments model

The [edict](https://github.com/cft0808/edict) project implements a strict Tang Dynasty bureaucracy: 12 agents across four layers (Crown Prince → Zhongshu → Menxia → Shangshu → Six Ministries). Every edict passes through drafting, mandatory review, and execution tiers.

| | NERV | edict |
|--|------|-------|
| Layers | 3 (tyg → workers → Gojo) | 4+ (strict hierarchy) |
| QA gate | 1 reviewer (Gojo), up to 3 rework rounds | Menxia can veto at any layer |
| Dispatch | Direct `sessions_send` | State machine auto-triggers next agent |
| Scheduling | idle→NEXT_TASK | Daemon thread + stall scanner (180s) |
| Complexity | Low — easy to adapt | High — full bureaucratic fidelity |
| Best for | Personal team, flexible workflows | Large teams, strict compliance |

NERV borrowed edict's ideas on state machine validation and mandatory review. edict's auto-trigger dispatch (state change → daemon sends message) is more reliable than NERV's `[LLM_SESSIONS_SEND]` marker approach — a known gap.

---

## Repository Layout

```
nerv-multi-agent/
├── setup.sh                     ← one-shot setup
├── .env.example                 ← config template
│
├── scripts/
│   ├── db.py                    ← data access (SQLite + Supabase)
│   ├── db.sh                    ← shell wrapper
│   ├── dispatch_task.sh         ← dispatch tasks to agents
│   ├── agent_workflow.py        ← agent lifecycle: start/done/rework/skip
│   ├── gojo_workflow.py         ← QA lifecycle: start/pass/fail
│   └── agent_health_check.sh   ← health monitoring + auto-redispatch
│
├── dashboard/
│   └── server.py                ← real-time dashboard (pure Python)
│
├── prompts/
│   ├── tyg/SOUL.md              ← orchestrator system prompt
│   └── agents/
│       ├── kira.md · asuka.md · rei.md · l.md · gojo.md
│
├── docs/
│   ├── architecture.md
│   ├── state-machine.md
│   └── setup.md
│
└── examples/
    └── pipeline-example.md
```

---

## Requirements

- [OpenClaw](https://docs.openclaw.ai) with named agents configured
- Python 3.8+
- Bash
- SQLite (built into Python stdlib) **or** Supabase

No npm. No Docker. No build step.

---

## License

MIT

---

---

# 中文

## 这是什么？

NERV 是一套跑在 [OpenClaw](https://docs.openclaw.ai) 上的多 Agent 编排框架。核心问题只有一个：**怎么让多个 LLM Agent 可靠地协作完成真实任务，不丢消息、不跳过质检、不卡死？**

灵感来自唐代的三省六部制——每道诏令都要经过中书省（起草）、门下省（审核）、尚书省（执行），再到六部落地。我们把同样的思路用到 Agent 协作上：每个任务的结果在交给用户之前，必须经过强制 QA 审查（Gojo）。

---

## 架构

```
用户
  ↓ 指令
tyg（主控）
  ├── Kira    数据取数 · 指标分析 · 图表生成
  ├── Asuka   资料收集 · 研究分析 · 知识整理
  ├── Rei     文档写作 · 内容审核 · 学城发布
  └── L       代码架构 · 技术方案 · 审计
        ↓ agent_workflow.py done
      Gojo（QA 审查官）
        ├── 通过 → 流转给下游 Agent 或通知用户
        ├── 打回（≤3次）→ 发返工请求给原 Agent
        └── 打回（>3次）→ qafailed，通知用户处理
```

---

## 快速上手

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
bash setup.sh
```

`setup.sh` 会自动：检查 Python 版本、生成 `.env`、初始化 SQLite 数据库、跑冒烟测试。

然后启动看板：

```bash
source .env
python3 dashboard/server.py
# → http://localhost:7878
```

---

## 任务状态流转

```
waiting → running → review → done ✅
                      ↓（Gojo 打回，最多 3 次）
                   running（retry=true）
                      ↓（超过 3 次）
                   qafailed 🚨
```

其他终态：`cancelled`（主控取消）、`blocked`（健康检测放弃重派）。

所有状态跳转由 `db.py` 校验，非法路径直接拒绝。

---

## 核心设计

**1. 数据库即 WAL（先写后说）**
每次状态变更先写库再执行下一步。session 崩溃、provider abort、context 截断都不会让任务状态错乱——数据库永远是真相来源。

**2. Agent 状态即调度器**
Agent idle 时 `db.py` 自动查 waiting 任务并升为 running（NEXT_TASK 机制）。不需要轮询，idle 本身就是调度事件。

**3. QA 审查是强制关卡**
所有任务结果必须过 Gojo。唯一例外：内部/配置类任务可用 `--skip-review` 跳过，但必须在任务指令里显式授权。

**4. 健康检测作兜底**
- 静默 10 分钟 → ⚠️ 告警
- 静默 15 分钟 → 🔍 主动询问 Agent
- 静默 30 分钟 → 🔴 标记离线，自动重派（最多 2 次），超限上报用户

---

## 与 edict 三省六部制对比

| | NERV | edict |
|--|------|-------|
| 层级 | 3 层（tyg → 执行 → Gojo） | 4+ 层（严格层级） |
| 质检 | Gojo，最多 3 轮返工 | 门下省可在任意层级封驳 |
| 派发 | 直接 sessions_send | 状态机自动触发下一 Agent |
| 调度 | idle→NEXT_TASK | Daemon 线程 + 180s 超时扫描 |
| 复杂度 | 低，易于定制 | 高，完整官僚体制 |
| 适合 | 个人团队、灵活工作流 | 大团队、合规要求高 |

NERV 借鉴了 edict 的状态机校验和强制审查思路。edict 的状态变更自动触发下一 Agent 派发机制比 NERV 的 `[LLM_SESSIONS_SEND]` 标记更可靠——这是 NERV 目前已知的设计缺口。

---

---

# 日本語

## これは何か？

NERV は [OpenClaw](https://docs.openclaw.ai) 上で動作するマルチエージェント・オーケストレーションフレームワークです。核心的な問いは一つ：**複数の LLM エージェントが実際のタスクを確実に協力して完成させるには、メッセージの喪失・品質チェックのスキップ・無限ハングをどう防ぐか？**

設計の着想は唐代の「三省六部制」から得ています。すべての勅令は中書省（起草）・門下省（審査）・尚書省（執行）を経てから六部に下達されました。同じ原則を Agent 協調に適用しています：すべてのタスク結果は、ユーザーに届く前に強制 QA レビュー（Gojo）を通過しなければなりません。

---

## アーキテクチャ

```
ユーザー
  ↓ 指示
tyg（オーケストレーター）
  ├── Kira    データ分析・クエリ実行・グラフ生成
  ├── Asuka   調査・情報収集・ナレッジ整理
  ├── Rei     文書作成・コンテンツレビュー・公開
  └── L       コード設計・技術方針・セキュリティ監査
        ↓ agent_workflow.py done
      Gojo（QAレビュアー）
        ├── 承認 → 次の Agent またはユーザーに通知
        ├── 差し戻し（≤3回）→ 元の Agent に修正依頼
        └── 差し戻し（>3回）→ qafailed、ユーザーに通知
```

---

## クイックスタート

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
bash setup.sh
source .env
python3 dashboard/server.py
# → http://localhost:7878
```

`setup.sh` が Python チェック・`.env` 生成・SQLite 初期化・スモークテストを自動実行します。

---

## タスクの状態遷移

```
waiting → running → review → done ✅
                      ↓（Gojo 差し戻し、最大3回）
                   running（retry=true）
                      ↓（4回目の差し戻し）
                   qafailed 🚨
```

---

## 主な設計方針

**1. データベースを WAL（先書き後実行）として使う**
状態変更は次のアクションの前に必ずDBに書き込む。コンテキスト切断やセッションクラッシュが起きても、タスク状態は壊れない。

**2. エージェントのアイドル遷移がスケジューラー**
`idle` に移行すると `db.py` が自動的に waiting タスクを running に昇格させる（NEXT_TASK）。ポーリングループ不要。

**3. QA レビューは必須ゲート**
全タスクは Gojo を通過する。例外は内部タスク（設定変更など）のみで、`--skip-review` を明示的に指定する必要がある。

**4. ヘルスモニタリングによる自動回復**
- 10分間無活動 → ⚠️ 警告アラート
- 15分間無活動 → 🔍 エージェントに問い合わせ
- 30分間無活動 → 🔴 オフラインとしてマーク、自動再dispatch（最大2回）、その後エスカレーション

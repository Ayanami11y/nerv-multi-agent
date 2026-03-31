# NERV — Multi-Agent Orchestration for OpenClaw

> 用你最喜欢的动漫角色组建一支 AI 工作团队。

[![OpenClaw Required](https://img.shields.io/badge/OpenClaw-Required-blue?style=flat-square)](https://openclaw.ai)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Agents](https://img.shields.io/badge/Agents-6_Specialized-8B5CF6?style=flat-square)]()
[![Dashboard](https://img.shields.io/badge/Dashboard-Real--time-F59E0B?style=flat-square)]()
[![Backend](https://img.shields.io/badge/Backend-SQLite_%2F_Supabase-EC4899?style=flat-square)]()
[![License](https://img.shields.io/badge/License-MIT-22C55E?style=flat-square)]()

[🚀 快速上手](#-快速上手) · [🏗 架构](#-架构) · [👥 成员](#-成员) · [📋 看板](#-看板) · [📚 文档](docs/) · [English](README_EN.md) · [日本語](README_JA.md)

---

大多数多 Agent 框架的问题是：**结果不可信**。AI 做完就交，没有人审查质量，出了问题也不知道哪步出的。

NERV 的思路是：**每个任务结果都必须经过专属 QA Agent（Gojo）审查**，通过才算完成，否则打回重做——最多三轮，超限上报你处理。加上健康监控和自动重派，整条流水线就算中途崩溃也能自动恢复。

六个角色，你给他们名字和性格，他们帮你干活。

---

## 🚀 快速上手

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
chmod +x install.sh && ./install.sh
```

`install.sh` 自动完成：
- ✅ 检查 Python 3.8+
- ✅ 生成 `.env` 配置文件（从 `.env.example` 复制）
- ✅ 初始化 SQLite 数据库 + 默认 Agent 数据
- ✅ 输出 OpenClaw Agent 配置指引（`openclaw.json`）
- ✅ 冒烟测试

**配置 IM 通道**（可选，用于 DISPATCH 自然语言派活）：

```bash
# .env 里选择一个通道：
DISPATCH_CHANNEL=feishu          # Feishu / compatible IM
DISPATCH_TARGET=agent:main        # tyg 的 OpenClaw session key

# 或飞书 webhook：
DISPATCH_CHANNEL=feishu
DISPATCH_FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/YOUR_TOKEN

# 或通用 webhook：
DISPATCH_CHANNEL=webhook
DISPATCH_TARGET=https://your-server.com/nerv/dispatch
```

启动看板：

```bash
source .env
python3 dashboard/server.py
# → http://localhost:7878
```

---

## 🏗 架构

```
                        ┌──────────────────┐
                        │      你           │
                        └────────┬─────────┘
                                 │ 下指令
                                 ▼
                        ┌──────────────────┐
                        │   tyg · 主控      │
                        │  拆解 · 派活 · 监控│
                        └──┬───┬────┬───┬──┘
                           │   │    │   │
              ┌────────────┘   │    │   └────────────┐
              ▼                ▼    ▼                 ▼
        ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐
        │  Kira    │  │  Asuka   │  │   Rei    │  │    L     │
        │ 取数·分析 │  │ 调研·整理 │  │ 写作·发布 │  │ 代码·设计 │
        └────┬─────┘  └────┬─────┘  └────┬─────┘  └────┬─────┘
             │              │              │              │
             └──────────────┴──────────────┴──────────────┘
                                    │
                      agent_workflow.py done
                                    │
                                    ▼
                        ┌──────────────────┐
                        │  Gojo · QA 审查   │
                        │  通过 → 流转/通知  │
                        │  打回 → 返工(≤3次) │
                        │  失败 → 上报你    │
                        └──────────────────┘
```

### 任务状态流转

```
waiting ──► running ──► review ──► done ✅
                           │
                    Gojo 打回（≤3次）
                           │
                        running（retry）
                           │
                    Gojo 打回（第4次）
                           │
                        qafailed 🚨
```

其他状态：`cancelled`（主控取消）· `blocked`（健康检测放弃重派）

所有状态跳转由 `db.py` 校验，非法路径直接拒绝。

---

## 👥 成员

| Agent | 角色 | 性格 |
|-------|------|------|
| **Kira** | 数据分析师 | 冷静精准，每个数据都要有来源 |
| **Asuka** | 调研员 | 强势但靠谱，任务从不半途而废 |
| **Rei** | 文档官 | 安静，零废话，所有对外文档都经她手 |
| **L** | 工程师 | 沉着，直击核心，代码写之前设计必须过关 |
| **Gojo** | QA 审查官 | 自信，标准高，"这个不够好，重做吧" |
| **tyg** | 主控 | 你，或者代表你行事的 Agent |

每个 Agent 都有一份 `SOUL.md`（在 `prompts/agents/`），把它加载为 OpenClaw 里的 System Prompt。
角色不是装饰——它让 Agent 在长任务和 context 重置后保持一致的行为。

---

## 📋 看板

纯 Python 实现（`dashboard/server.py`，约 1200 行），无需 Node、npm 或编译步骤。

**功能：**
- 任务看板：按状态列展示所有任务，支持搜索和筛选
- Agent 状态卡片：实时 idle / busy / offline
- 审查轮次追踪：每个任务经历了几轮 QA
- 时间线：任务流转完整记录
- 自动刷新（30 秒）
- **＋ DISPATCH 按钮**：点击弹窗填表，直接在看板里登记新任务

```bash
source .env
NERV_PORT=8080 python3 dashboard/server.py   # 自定义端口
```

### HTTP API

看板同时提供 REST API（同端口），适合脚本或其他系统集成：

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/data` | 获取所有 agents + tasks + milestones |
| `GET` | `/api/version` | 获取 server.py 文件时间戳（热重载检测） |
| `POST` | `/api/task/new` | 登记新任务（status: waiting）+ 返回最新数据 |
| `POST` | `/api/task/cancel` | 取消任务 |
| `POST` | `/api/agent/status` | 手动重置 agent 状态（恢复卡死） |
| `POST` | `/api/dispatch/nl` | 自然语言派活：转发请求给 tyg |
| `POST` | `/api/dispatch/send` | 向指定 agent 发送任务指令 |

```bash
# 登记一个任务
curl -s -X POST http://localhost:7878/api/task/new \
  -H "Content-Type: application/json" \
  -d '{"task_id":"task_001","assigned_to":"kira","title":"周报整理","next_step":"rei"}'

# 某个 agent 崩溃卡在 busy，手动重置
curl -s -X POST http://localhost:7878/api/agent/status \
  -H "Content-Type: application/json" \
  -d '{"agent_id":"kira","status":"idle"}'
```

完整 API 文档见 [docs/api.md](docs/api.md)。

> ⚠️ `POST /api/task/new` 只写数据库。Agent 还需要收到具体指令才会开始干活——用 `dispatch_task.sh` 把这两步合在一起。

### DISPATCH 自然语言模式

看板右上角的 **＋ DISPATCH** 按钮支持两种模式：

| 模式 | 说明 |
|------|------|
| **结构化模式** | 填写 task_id / 分配 agent / 需求描述，直接写入数据库并通知 agent |
| **自然语言模式** | 用普通话描述你想要的，发给 tyg，tyg 理解后拆解任务并自动派活 |

自然语言模式工作原理：

```
你在看板 → 输入文字描述
             ↓
   POST /api/dispatch/nl
             ↓
   server.py 通过配置的 IM 通道发消息给 tyg
             ↓
   tyg 收到消息，理解意图
             ↓
   tyg 拆解成具体任务，调用 dispatch_task.sh 派活
```

### 多 IM 平台接入

NERV 支持多种通道转发 DISPATCH 消息给 tyg：

#### Feishu（默认）（默认）

适用于 OpenClaw 多 agent 部署（本机通信）：

```bash
DISPATCH_CHANNEL=feishu
DISPATCH_TARGET=agent:main   # tyg 的 OpenClaw session key
GATEWAY_URL=http://localhost:18789
GATEWAY_TOKEN=your-gateway-token
```

#### 飞书 Feishu

通过飞书机器人 Incoming Webhook：

1. 在飞书开放平台创建机器人，进入「消息推送」→「Webhook」获取地址
2. 配置环境变量：

```bash
DISPATCH_CHANNEL=feishu
DISPATCH_FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/YOUR_WEBHOOK_TOKEN
```

3. tyg 会收到格式为 `{"msg_type":"text","content":{"text":"..."}}` 的消息

> 若需要卡片消息格式，修改 `dashboard/server.py` 中 `_send_to_openclaw()` 的 `feishu` 分支。

#### 通用 Webhook

适用于任何支持 HTTP POST 的 IM / 自动化系统：

```bash
DISPATCH_CHANNEL=webhook
DISPATCH_TARGET=https://your-server.com/nerv/receive
```

Server 会 POST `{"message": "...", "target": "..."}` 到该 URL，由你的服务转发给 tyg。

#### OpenClaw Gateway（直接）

适用于 tyg 跑在同机 OpenClaw 上：

```bash
DISPATCH_CHANNEL=openclaw
DISPATCH_TARGET=agent:main   # tyg 的 session key
GATEWAY_URL=http://localhost:18789
GATEWAY_TOKEN=your-token
```

| 通道 | `DISPATCH_CHANNEL` 值 | 需要的额外配置 |
|------|----------------------|----------------|
| Feishu（默认） | `feishu` | `DISPATCH_TARGET` (session key), `GATEWAY_URL`, `GATEWAY_TOKEN` |
| 飞书 | `feishu` | `DISPATCH_FEISHU_WEBHOOK` |
| 通用 Webhook | `webhook` | `DISPATCH_TARGET` (HTTP URL) |
| OpenClaw 直连 | `openclaw` | `DISPATCH_TARGET`, `GATEWAY_URL`, `GATEWAY_TOKEN` |

---

## 🔧 核心脚本

### 派活

```bash
bash scripts/dispatch_task.sh \
  kira \                          # 目标 agent
  "task_weekly_001" \             # 任务 ID
  "周报数据整理" \                 # 标题
  "整理本周关键指标，输出摘要" \   # 需求描述
  "rei" \                         # 完成后流转给谁（rei / tyg / ...）
  "【任务】task_id: task_weekly_001.
1) python3 agent_workflow.py start kira task_weekly_001 '周报'
2) 查询本周关键指标数据
3) python3 agent_workflow.py done kira task_weekly_001 '<摘要>' 'rei' '周报' '整理指标'"
```

### Agent 执行模板

```bash
# 任务开始
python3 agent_workflow.py start kira task_weekly_001 "周报数据整理"

# 任务完成（提交 Gojo 审查）
python3 agent_workflow.py done kira task_weekly_001 "输出摘要" "rei" "周报" "整理指标"

# 收到返工请求后重提交
python3 agent_workflow.py rework kira task_weekly_001 "修改说明"

# 内部任务跳过审查（需授权）
python3 agent_workflow.py skip kira task_weekly_001 "完成说明"
```

### 健康检测

```bash
bash scripts/agent_health_check.sh            # 检查所有 agent
bash scripts/agent_health_check.sh rei        # 检查指定 agent
bash scripts/agent_health_check.sh --dry-run  # 预览模式
```

三档阈值：

| 静默时间 | 动作 |
|----------|------|
| 10 分钟 | ⚠️ 发告警通知 |
| 15 分钟 | 🔍 主动询问 agent 状态 |
| 30 分钟 | 🔴 标记离线，自动重派（最多 2 次），超限上报你 |

挂 cron 持续监控：
```bash
*/5 * * * * bash /path/to/nerv/scripts/agent_health_check.sh
```

---

## 🗄 数据后端

### SQLite（默认，零配置）

克隆即用，数据库文件在 `scripts/nerv.db`。

```bash
python3 scripts/db.py init          # 初始化（setup.sh 会自动执行）
python3 scripts/db.py agent list    # 查看 agent 状态
python3 scripts/db.py task list --status running
```

### Supabase（多机共享）

在 `.env` 里设置：
```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-anon-key
```

同一份代码，自动切换后端，其余配置不变。建表 SQL 见 [docs/setup.md](docs/setup.md)。

---

## 📁 目录结构

```
nerv-multi-agent/
├── install.sh                   ← 一键安装
├── .env.example                 ← 配置模板
│
├── scripts/
│   ├── db.py                    ← 数据访问层（SQLite / Supabase）
│   ├── db.sh                    ← Shell 封装
│   ├── dispatch_task.sh         ← 任务派发
│   ├── agent_workflow.py        ← Agent 生命周期（start/done/rework/skip）
│   ├── gojo_workflow.py         ← QA 生命周期（start/pass/fail）
│   └── agent_health_check.sh   ← 健康监控 + 自动重派
│
├── dashboard/
│   ├── server.py                ← 实时看板（纯 Python）
│   └── config.example.json      ← 配置模板（含 DISPATCH 通道选项）
│
├── prompts/
│   ├── tyg/SOUL.md              ← 主控 System Prompt
│   └── agents/
│       ├── kira.md
│       ├── asuka.md
│       ├── rei.md
│       ├── l.md
│       └── gojo.md
│
├── docs/
│   ├── getting-started.md
│   ├── architecture.md
│   ├── state-machine.md
│   └── setup.md
│
└── examples/
    └── pipeline-example.md      ← 调研→写作流水线示例
```

---

## 📦 依赖

- [OpenClaw](https://openclaw.ai) · 已配置多个命名 Agent
- Python 3.8+
- Bash
- SQLite（Python 内置）**或** Supabase

无 npm，无 Docker，无编译步骤。

---

## License

MIT

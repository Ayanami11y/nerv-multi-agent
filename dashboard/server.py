#!/usr/bin/env python3
"""NERV Dashboard Server — port 7878"""

import http.server, json, urllib.request, threading, time
from datetime import datetime, timezone, timedelta

import os, sys as _sys
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# Backend: SQLite (default) or Supabase (set SUPABASE_URL + SUPABASE_ANON_KEY)
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
ANON_KEY     = os.environ.get("SUPABASE_ANON_KEY", "")
PORT         = int(os.environ.get("NERV_PORT", "7878"))
GATEWAY_URL   = os.environ.get("GATEWAY_URL",  "http://localhost:18789")
GATEWAY_TOKEN = os.environ.get("GATEWAY_TOKEN", "")

# Dispatch channel: feishu | feishu | webhook
DISPATCH_CHANNEL = os.environ.get("DISPATCH_CHANNEL", "feishu")
# Bot/user target for DISPATCH notifications (IM user ID, webhook URL, etc.)
DISPATCH_TARGET  = os.environ.get("DISPATCH_TARGET", "")
DISPATCH_FEISHU_WEBHOOK = os.environ.get("DISPATCH_FEISHU_WEBHOOK", "")

# Hot-reload: track server.py mtime
_SERVER_FILE  = os.path.abspath(__file__)
_SERVER_MTIME = os.path.getmtime(_SERVER_FILE)

_sys.path.insert(0, _SCRIPT_DIR)
import db as _db

AGENT_META = {
    "tyg":   {"abilities":["Task Orchestration","Agent Dispatch","Progress Monitoring","Quality Control","Strategic Planning"],
              "milestones":["NERV team setup","Gojo QA system online","Pipeline automation","Dashboard launch"]},
    "kira":  {"abilities":["Data Query","Log Analysis","Metrics","SQL Execution","Chart Gen"],
              "milestones":["First automated data query","Anomaly detection pipeline"]},
    "asuka": {"abilities":["Research","Web Search","Doc Collection","Competitive Analysis","Archiving"],
              "milestones":["First multi-source research task","Knowledge base setup"]},
    "rei":   {"abilities":["Document Writing","Content Review","Wiki Publishing","Formatting","Summarization"],
              "milestones":["NERV system design doc","12+ document outputs"]},
    "l":     {"abilities":["Code Architecture","Technical Design","Code Review","Security Audit","System Design"],
              "milestones":["Full codebase security audit","P0 vulnerability discovery"]},
    "gojo":  {"abilities":["Task Review","Quality Assessment","Rework Feedback","Compliance Check","Final Decision"],
              "milestones":["QA system v1 launch","First 3-round review cycle"]},
}

# EVA unit colors per agent
AGENT_COLORS = {
    "kira":  {"accent": "#7c3aed", "glow": "rgba(124,58,237,0.3)",  "border_top": "#7c3aed"},  # EVA-00 purple
    "asuka": {"accent": "#e63946", "glow": "rgba(230,57,70,0.3)",   "border_top": "#e63946"},  # EVA-02 red
    "rei":   {"accent": "#2563eb", "glow": "rgba(37,99,235,0.3)",   "border_top": "#2563eb"},  # EVA-00 blue
    "l":     {"accent": "#d97706", "glow": "rgba(217,119,6,0.3)",   "border_top": "#d97706"},  # amber
    "gojo":  {"accent": "#06b6d4", "glow": "rgba(6,182,212,0.3)",   "border_top": "#06b6d4"},  # cyan
}

# NERV logo as inline SVG (adapted from official mark)
NERV_SVG = """<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:100%">
  <!-- leaf/fig silhouette -->
  <path d="M65 8 C80 5, 105 15, 110 35 C118 58, 105 85, 85 95 C75 100, 60 98, 55 90 C45 75, 50 50, 60 35 Z"
        fill="currentColor" opacity="0.85"/>
  <!-- diagonal slash -->
  <line x1="40" y1="10" x2="90" y2="100" stroke="currentColor" stroke-width="7" stroke-linecap="round"/>
  <!-- NERV letters -->
  <text x="12" y="52" font-family="serif" font-weight="900" font-size="36" fill="currentColor" letter-spacing="-1">NE</text>
  <text x="12" y="88" font-family="serif" font-weight="900" font-size="36" fill="currentColor" letter-spacing="-1">RV</text>
  <!-- arc text -->
  <path id="arc" d="M 18 102 A 50 50 0 0 0 102 102" fill="none"/>
  <text font-family="serif" font-size="6.5" fill="currentColor" letter-spacing="1.2">
    <textPath href="#arc">GOD'S IN HIS HEAVEN. ALL'S RIGHT WITH THE WORLD.</textPath>
  </text>
</svg>"""

NERV_FAVICON_SVG = """<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg">
  <rect width="120" height="120" fill="#0a0005"/>
  <g fill="#cc2200">
    <path d="M65 8 C80 5, 105 15, 110 35 C118 58, 105 85, 85 95 C75 100, 60 98, 55 90 C45 75, 50 50, 60 35 Z" opacity="0.85"/>
    <line x1="40" y1="10" x2="90" y2="100" stroke="#cc2200" stroke-width="7" stroke-linecap="round"/>
    <text x="12" y="52" font-family="serif" font-weight="900" font-size="36" letter-spacing="-1">NE</text>
    <text x="12" y="88" font-family="serif" font-weight="900" font-size="36" letter-spacing="-1">RV</text>
  </g>
</svg>"""

import base64
NERV_FAVICON_B64 = base64.b64encode(NERV_FAVICON_SVG.encode()).decode()

# ── Data access (via db.py — SQLite or Supabase) ──────────────
def get_data():
    try:    agents = _db.agent_list()
    except: agents = []
    try:    tasks  = _db.task_list(limit=100)
    except: tasks  = []
    return agents, tasks, []  # milestones optional


# ── Background cache ──────────────────────────────────────────
_cache = {"agents": [], "tasks": [], "milestones": [], "updated": None}
_cache_lock = threading.Lock()

def _refresh_cache():
    """Refresh cache once (non-blocking). Call after any write to avoid read-after-write race."""
    try:
        agents, tasks, milestones = get_data()
        with _cache_lock:
            _cache["agents"]     = agents
            _cache["tasks"]      = tasks
            _cache["milestones"] = milestones
            _cache["updated"]    = datetime.now(timezone.utc)
    except Exception:
        pass

def _refresh_cache_loop():
    """Background loop: refresh every 20s."""
    while True:
        _refresh_cache()
        time.sleep(20)

def get_cached_data():
    with _cache_lock:
        return _cache["agents"], _cache["tasks"], _cache["milestones"]

def fmt_ago(ts):
    if not ts: return "-"
    try:
        s = ts.replace("+08:00","+0800")
        fmt = "%Y-%m-%dT%H:%M:%S.%f%z" if "." in s else "%Y-%m-%dT%H:%M:%S%z"
        dt = datetime.strptime(s, fmt)
        mins = int((datetime.now(timezone(timedelta(hours=8))) - dt).total_seconds()/60)
        if mins < 1:    return "刚刚"
        if mins < 60:   return str(mins)+"m前"
        if mins < 1440: return str(mins//60)+"h前"
        return str(mins//1440)+"d前"
    except: return ts[:10]

def h(s):
    return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace('"',"&quot;")

# ── DISPATCH: send task instruction to target agent/user ──────
def _send_to_openclaw(channel: str, target: str, message: str) -> bool:
    """
    Send a message through the configured dispatch channel.

    Channels:
      feishu  — Feishu / any compatible IM.
                 Uses `openclaw agent` CLI (falls back to LLM_SESSIONS_SEND marker).
      feishu   — Feishu bot via incoming webhook.
                 Set DISPATCH_FEISHU_WEBHOOK env var.
      webhook  — Generic HTTP POST webhook.
                 Set DISPATCH_TARGET to the webhook URL.
      openclaw — Direct OpenClaw gateway sessions_send.
                 Set GATEWAY_URL + GATEWAY_TOKEN.
    """
    import subprocess as _subp, urllib.request as _req, json as _json

    if channel == "feishu":
        webhook_url = os.environ.get("DISPATCH_FEISHU_WEBHOOK", "")
        if not webhook_url:
            print("  ⚠️  DISPATCH_FEISHU_WEBHOOK not set")
            return False
        payload = _json.dumps({
            "msg_type": "text",
            "content": {"text": message}
        }).encode()
        try:
            r = _req.urlopen(_req.Request(
                webhook_url, data=payload,
                headers={"Content-Type": "application/json"}
            ), timeout=10)
            return r.status == 200
        except Exception as e:
            print(f"  ⚠️  Feishu webhook error: {e}")
            return False

    elif channel == "webhook":
        if not target:
            print("  ⚠️  DISPATCH_TARGET (webhook URL) not set")
            return False
        payload = _json.dumps({"message": message, "target": target}).encode()
        try:
            r = _req.urlopen(_req.Request(
                target, data=payload,
                headers={"Content-Type": "application/json"}
            ), timeout=10)
            return r.status in (200, 201, 204)
        except Exception as e:
            print(f"  ⚠️  Webhook error: {e}")
            return False

    elif channel == "openclaw":
        # Send via OpenClaw gateway API
        gw_url   = os.environ.get("GATEWAY_URL", "http://localhost:18789")
        gw_token = os.environ.get("GATEWAY_TOKEN", "")
        if not target:
            print("  ⚠️  DISPATCH_TARGET (session key) not set for openclaw channel")
            return False
        try:
            payload = _json.dumps({"sessionKey": target, "message": message}).encode()
            req = _req.Request(
                f"{gw_url}/sessions/{target}/send",
                data=payload,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {gw_token}"}
            )
            r = _req.urlopen(req, timeout=10)
            return r.status in (200, 201)
        except Exception as e:
            print(f"  ⚠️  OpenClaw gateway error: {e}")
            return False

    else:
        # feishu (default): use openclaw agent CLI
        # target is expected to be a session key like "agent:main:feishu:direct:<uid>"
        # or an agent id like "tyg"
        agent_id = None
        import re as _re
        m = _re.match(r"agent:([^:]+):main", target) if target else None
        if m:
            agent_id = m.group(1)
        elif target and ":" not in target:
            agent_id = target

        if agent_id:
            try:
                r = _subp.run(
                    ["openclaw", "agent", "--agent", agent_id, "-m", message, "--timeout", "30"],
                    capture_output=True, text=True, timeout=35
                )
                if r.returncode == 0:
                    return True
                print(f"  ⚠️  openclaw agent returned {r.returncode}")
            except FileNotFoundError:
                print("  ⚠️  openclaw CLI not found")
            except Exception as e:
                print(f"  ⚠️  openclaw error: {e}")

        # Fallback: LLM marker (calling agent's LLM will act on this)
        print(f"\n[LLM_SESSIONS_SEND] sessionKey={target}")
        print("====")
        print(message)
        print("====\n")
        return False


# ── Render ───────────────────────────────────────────────────
def render_commander(tyg, milestones):
    status_cfg = {
        "done":        ("#4ade80",  "✓"),
        "in-progress": ("#fbbf24", "◉"),
        "in_progress": ("#fbbf24", "◉"),
        "todo":        ("#3a6a7a",  "○"),
    }
    ms_items = []
    for m in milestones:
        s     = m.get("status", "done")
        color, icon = status_cfg.get(s, ("#3a6a7a", "○"))
        owner = h(m.get("owner",""))
        title = h(m.get("title",""))
        ms_items.append(
            '<li class="ms-item">'
            '<span class="ms-icon" style="color:'+color+'">'+icon+'</span>'
            '<span class="ms-text">'+title+'</span>'
            '</li>'
        )
    ms_html = "".join(ms_items) or '<li class="ms-item"><span class="ms-text ms-empty">暂无里程碑</span></li>'

    tc = tyg.get("task_count", 0)
    la = fmt_ago(tyg.get("last_active", ""))
    day_start = datetime(2026, 3, 17, tzinfo=timezone(timedelta(hours=8)))
    day_num = max(1, int((datetime.now(timezone(timedelta(hours=8))) - day_start).days) + 1)

    return (
        '<div class="section-title">COMMANDER</div>'
        '<div class="commander-wrap">'
        # left: identity
        '<div class="commander-card">'
        '<div class="nerv-logo-sm" style="color:#cc2200">' + NERV_SVG + '</div>'
        '<div class="commander-info">'
        '<div class="commander-name">' + h(tyg.get("name","tyg")) + '</div>'
        '<div class="commander-role">SUPREME COMMANDER</div>'
        ''
        '</div>'
        '</div>'
        # right: milestones
        '<div class="milestone-card">'
        '<div class="milestone-card-title" onclick="toggleMissionLog(this)">MISSION LOG</div>'
        '<ul class="ms-list" id="mission-log-list">' + ms_html + '</ul>'
        '</div>'
        '</div>'
    )

def render_workflow():
    # Build each node; GOJO gets inline output badges
    nodes = [
        ("👑", "FY",    "发布指令", "#cc2200"),
        ("🧭", "TYG",   "拆解派发", "#7c3aed"),
        ("⚡", "AGENT", "执行任务", "#0891b2"),
        ("👁️", "GOJO",  "QA审查",   "#059669"),
        ("✅", "DONE",  "完成汇报", "#4ade80"),
    ]
    node_html = ""
    for i, (emoji, label, desc, color) in enumerate(nodes):
        node_html += (
            '<div class="wf-node" style="--nc:'+color+'">'
            '<div class="wf-icon">'+emoji+'</div>'
            '<div class="wf-label">'+label+'</div>'
            '<div class="wf-desc">'+desc+'</div>'
            '</div>'
        )
        if i < len(nodes) - 1:
            node_html += '<div class="wf-arrow">›</div>'

    # GOJO output as a compact sub-row below the flow
    gojo_html = (
        '<div class="wf-gojo-row">'
        '<span class="wf-gojo-label">GOJO OUTPUT</span>'
        '<div class="wf-gojo-badges">'
        '<span class="wf-gbadge" style="--bc:#4ade80">✅ 通过 → DONE</span>'
        '<span class="wf-gbadge" style="--bc:#fbbf24">🔁 打回重做 → running</span>'
        '<span class="wf-gbadge" style="--bc:#f87171">🔴 ×3 超限 → qafailed</span>'
        '</div>'
        '<span class="wf-gojo-rule">最多3轮审查 · 不通过自动打回 · 超限终止任务</span>'
        '</div>'
    )

    rules = [
        ("⏸️", "waiting → NEXT_TASK 自动触发"),
        ("🛑", "每步前检查 stopped → 软中断"),
        ("👁️", "Gojo 最多3轮，超限 qafailed"),
    ]
    rule_html = "".join(
        '<div class="wf-rule"><span>'+e+'</span><span>'+t+'</span></div>'
        for e,t in rules
    )

    return (
        '<div class="section-title">WORKFLOW</div>'
        '<div class="workflow-card">'
        '<div class="wf-flow">'+node_html+'</div>'
        + gojo_html +
        '<div class="wf-rules">'+rule_html+'</div>'
        '</div>'
    )

def render_agent_cards(crew, tasks):
    from collections import defaultdict
    task_map = defaultdict(list)
    for t in tasks:
        ag = t.get("assigned_to","")
        if not ag: continue
        tid = t.get("task_id","")
        if ag == "gojo":
            if tid.startswith("review_"):
                task_map[ag].append(t)
        else:
            if not tid.startswith("review_"):
                task_map[ag].append(t)

    cards = []
    for a in crew:
        aid    = a["id"]
        status = a.get("status","idle")
        emoji  = a.get("emoji","🤖")
        name   = h(a.get("name",aid))
        role   = h(a.get("role",""))
        tc     = a.get("task_count",0)
        ac     = a.get("alert_count",0)
        la     = fmt_ago(a.get("last_active",""))
        col    = AGENT_COLORS.get(aid, {"accent":"#00d4ff","glow":"rgba(0,212,255,0.25)","border_top":"#00d4ff"})
        accent = col["accent"]
        glow   = col["glow"]
        btop   = col["border_top"]

        status_dot_color = {
            "idle":"#4ade80","busy":"#fbbf24","running":"#fbbf24","alert":"#f87171"
        }.get(status, "#4ade80")

        recent = task_map.get(aid, [])[:2]
        tasks_html = ""
        for t in recent:
            ts   = t.get("status","")
            ttl  = h((t.get("title","") or t.get("task_id",""))[:40])
            ago  = fmt_ago(t.get("updated_at",""))
            dot_color = {
                "done":"#4ade80","running":"#fbbf24",
                "review":"#fb923c","qafailed":"#f87171"
            }.get(ts, "#3a6a7a")
            tasks_html += (
                '<div class="agent-task-item">'
                '<span class="agent-task-dot" style="background:'+dot_color+'"></span>'
                '<span class="agent-task-title">'+ttl+'</span>'
                '<span class="agent-task-time">'+ago+'</span>'
                '</div>'
            )
        if not tasks_html:
            tasks_html = '<div class="agent-task-empty">// NO ACTIVE TASKS</div>'

        alert_html = ('<span class="alert-badge">⚠ '+str(ac)+'</span>') if ac else ""

        cards.append(
            '<div class="agent-card '+status+'" '
            'style="--agent-accent:'+accent+';--agent-glow:'+glow+';border-top:2px solid '+btop+'" '
            'data-id="'+aid+'" data-emoji="'+emoji+'" '
            'data-name="'+name+'" data-role="'+role+'" data-status="'+status+'" '
            'onclick="openSidebar(\''+aid+'\')">'
            # corner cut via ::after is CSS-only now
            '<div class="agent-header">'
            '<div class="agent-emoji-name">'
            '<span class="agent-emoji">'+emoji+'</span>'
            '<span class="agent-name">'+name+'</span>'
            '</div>'
            '<span class="status-dot" style="background:'+status_dot_color+';box-shadow:0 0 6px '+status_dot_color+'"></span>'
            '</div>'
            '<div class="agent-role">'+role+'</div>'
            '<div class="agent-tasks-list">'+tasks_html+'</div>'
            '<div class="agent-meta">'
            '<span class="meta-tasks">'+str(tc)+' tasks</span>'
            + alert_html +
            '<span class="meta-time ml">'+la+'</span>'
            '</div>'
            '</div>'
        )

    # 5 agents: row of 2 + row of 3
    row1 = cards[:2]
    row2 = cards[2:]
    html = (
        '<div class="section-title">EVANGELION UNITS</div>'
        '<div class="agents-grid">'+"".join(row1)+"</div>"
    )
    if row2:
        html += '<div class="agents-grid-row2">'+"".join(row2)+"</div>"
    return html

def build_sidebar():
    return """
<div class="sidebar" id="sidebar">
  <div class="sidebar-header">
    <div class="sidebar-agent-info">
      <span class="sidebar-emoji" id="sb-emoji"></span>
      <div>
        <div class="sidebar-name" id="sb-name"></div>
        <div class="sidebar-role" id="sb-role"></div>
      </div>
    </div>
    <div style="display:flex;align-items:center;gap:8px;">
      <span class="tag" id="sb-status"></span>
      <button class="sidebar-close" onclick="closeSidebar()">✕</button>
    </div>
  </div>
  <div class="sidebar-body">
    <div class="sidebar-section">
      <div class="sidebar-section-title">CAPABILITIES</div>
      <div class="ability-tags" id="sb-abilities"></div>
    </div>
    <div class="sidebar-section">
      <div class="sidebar-section-title">ACHIEVEMENTS</div>
      <ul class="milestone-list" id="sb-milestones"></ul>
    </div>
    <div class="sidebar-section">
      <div class="sidebar-section-title">RECENT TASKS</div>
      <div id="sb-recent-tasks"></div>
    </div>
  </div>
</div>
"""

def build_page(agents, tasks, milestones):
    now_str = datetime.now(timezone(timedelta(hours=8))).strftime("%H:%M:%S")
    tyg  = next((a for a in agents if a["id"]=="tyg"), {})
    crew = [a for a in agents if a["id"]!="tyg"]

    tasks_json      = json.dumps(tasks, ensure_ascii=False)
    agent_meta_json = json.dumps(AGENT_META, ensure_ascii=False)
    script = JS.replace("__TASKS_JSON__", tasks_json).replace("__AGENT_META_JSON__", agent_meta_json)

    # count stats
    total_tasks = len(tasks)
    running_tasks = sum(1 for t in tasks if t.get("status") in ("running","review"))
    done_today = sum(1 for t in tasks if t.get("status") == "done")

    return (
        "<!DOCTYPE html><html lang='zh'><head>"
        "<meta charset='UTF-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1.0'>"
        "<title>NERV — Multi-Agent Control</title>"
        "<link rel='icon' type='image/svg+xml' href='data:image/svg+xml;base64,"+NERV_FAVICON_B64+"'>"
        "<link rel='preconnect' href='https://fonts.googleapis.com'>"
        "<link href='https://fonts.googleapis.com/css2?family=Share+Tech+Mono&family=Orbitron:wght@400;700;900&family=Inter:wght@300;400;500;600&display=swap' rel='stylesheet'>"
        "<style>"+CSS+"</style>"
        "</head><body>"
        "<div class='layout'>"
        "<div class='main' id='main'>"

        # ── Header ──
        "<header class='header'>"
        "<div class='header-left'>"
        "<div class='nerv-logo-header' style='color:#cc2200'>"+NERV_SVG+"</div>"
        "<div>"
        "<h1>NERV DASHBOARD</h1>"
        "<div class='subtitle'>MULTI-AGENT TASK CONTROL CENTER</div>"
        "</div>"
        "</div>"
        "<div class='header-stats'>"
        "<div class='hstat'><span class='hstat-val'>"+str(len(crew)+1)+"</span><span class='hstat-lbl'>UNITS</span></div>"
        "<div class='hstat'><span class='hstat-val eva-running'>"+str(running_tasks)+"</span><span class='hstat-lbl'>ACTIVE</span></div>"
        "<div class='hstat'><span class='hstat-val'>"+str(total_tasks)+"</span><span class='hstat-lbl'>TOTAL</span></div>"
        "<div class='hstat'><span class='hstat-val' id='clock'>"+now_str+"</span><span class='hstat-lbl'>TIME</span></div>"
        "</div>"
        "<button class='refresh-btn dispatch-btn' onclick='openDispatch()'>＋ DISPATCH</button>"
        "<button class='refresh-btn' onclick='location.reload()'>↻ RELOAD</button>"
        "</header>"
        + render_commander(tyg, milestones)
        + render_workflow()
        + render_agent_cards(crew, tasks)
        + "</div>"  # /main
        + build_sidebar()
        + "</div>"  # /layout
        # Task detail modal
        + "<div class='modal-overlay' id='modal' onclick='closeModal(event)'>"
        + "<div class='modal'>"
        + "<div class='modal-header'>"
        + "<div class='modal-title' id='modal-title'></div>"
        + "<button class='modal-close' onclick=\"document.getElementById('modal').classList.remove('open')\">✕</button>"
        + "</div>"
        + "<div id='modal-body'></div>"
        + "</div>"
        + "</div>"
        # Dispatch modal
        + """<div class='modal-overlay' id='dispatch-modal' onclick='closeDispatch(event)'>
<div class='modal' style='max-width:480px'>
<div class='modal-header'>
  <div class='modal-title'>＋ DISPATCH TASK</div>
  <button class='modal-close' onclick='closeDispatch()'>✕</button>
</div>
<form onsubmit='submitDispatch(event)' style='padding:20px;display:flex;flex-direction:column;gap:14px'>
  <div style='display:flex;justify-content:flex-end'>
    <button id='dm-mode-toggle' type='button' onclick='toggleDispatchMode()' style='background:transparent;border:1px solid var(--border);color:var(--cyan);padding:4px 10px;font-family:monospace;font-size:10px;letter-spacing:1px;cursor:pointer'>切换自然语言模式</button>
  </div>
  <!-- Structured fields -->
  <div id='dm-structured-fields' style='display:flex;flex-direction:column;gap:14px'>
    <div>
      <label style='color:var(--cyan);font-size:11px;letter-spacing:1px'>TASK ID</label>
      <input id='dm-task-id' style='width:100%;margin-top:4px;background:var(--bg2);border:1px solid var(--border);color:var(--fg);padding:8px;font-family:monospace;font-size:13px;box-sizing:border-box' />
    </div>
    <div style='display:grid;grid-template-columns:1fr 1fr;gap:12px'>
      <div>
        <label style='color:var(--cyan);font-size:11px;letter-spacing:1px'>ASSIGN TO</label>
        <select id='dm-agent' style='width:100%;margin-top:4px;background:var(--bg2);border:1px solid var(--border);color:var(--fg);padding:8px;font-family:monospace;font-size:13px;box-sizing:border-box'>
          <option value='kira'>Kira</option>
          <option value='asuka'>Asuka</option>
          <option value='rei'>Rei</option>
          <option value='l'>L</option>
          <option value='gojo'>Gojo</option>
        </select>
      </div>
      <div>
        <label style='color:var(--cyan);font-size:11px;letter-spacing:1px'>NEXT STEP</label>
        <select id='dm-next' style='width:100%;margin-top:4px;background:var(--bg2);border:1px solid var(--border);color:var(--fg);padding:8px;font-family:monospace;font-size:13px;box-sizing:border-box'>
          <option value='tyg'>tyg (done)</option>
          <option value='rei'>Rei</option>
          <option value='kira'>Kira</option>
          <option value='asuka'>Asuka</option>
          <option value='l'>L</option>
        </select>
      </div>
    </div>
    <div>
      <label style='color:var(--cyan);font-size:11px;letter-spacing:1px'>TITLE</label>
      <input id='dm-title' style='width:100%;margin-top:4px;background:var(--bg2);border:1px solid var(--border);color:var(--fg);padding:8px;font-family:monospace;font-size:13px;box-sizing:border-box' />
    </div>
    <div>
      <label style='color:var(--cyan);font-size:11px;letter-spacing:1px'>REQUIREMENT</label>
      <textarea id='dm-input' rows='3' style='width:100%;margin-top:4px;background:var(--bg2);border:1px solid var(--border);color:var(--fg);padding:8px;font-family:monospace;font-size:13px;resize:vertical;box-sizing:border-box'></textarea>
    </div>
    <div style='font-size:11px;color:var(--gray2);line-height:1.5'>
      ⚠️ Registers the task in the database and sends instruction to the agent via OpenClaw.
    </div>
  </div>
  <!-- NL mode fields -->
  <div id='dm-nl-fields' style='display:none;flex-direction:column;gap:14px'>
    <div>
      <label style='color:var(--cyan);font-size:11px;letter-spacing:1px'>NATURAL LANGUAGE REQUEST</label>
      <textarea id='dm-nl-input' rows='5' placeholder='Describe what you want in plain language. tyg will receive this and create/dispatch the task.' style='width:100%;margin-top:4px;background:var(--bg2);border:1px solid var(--border);color:var(--fg);padding:8px;font-family:monospace;font-size:13px;resize:vertical;box-sizing:border-box'></textarea>
    </div>
    <div style='font-size:11px;color:var(--gray2);line-height:1.5'>
      ✉️ Your request will be sent to tyg via the configured IM channel (feishu / feishu / webhook).
      tyg will understand the intent, create the task, and dispatch it.
    </div>
  </div>
  <div id='dm-result' style='min-height:18px;font-size:12px'></div>
  <button id='dm-submit' type='submit' style='background:var(--nerv-red);color:#fff;border:none;padding:10px;font-family:monospace;font-size:13px;letter-spacing:1px;cursor:pointer'>DISPATCH</button>
</form>
</div>
</div>"""
        + "<script>"+script+"</script>"
        + "</body></html>"
    )


CSS = """
:root {
  /* EVA color system */
  --bg:        #05020a;
  --bg2:       #080510;
  --card:      #0c0816;
  --card2:     #100d1a;
  --border:    #1a1030;
  --border2:   #221540;

  /* EVA-01: purple/green (Unit 1 — Shinji) */
  --eva01-purple: #6d28d9;
  --eva01-green:  #16a34a;
  --eva01-neon:   #4ade80;

  /* EVA-02: red/orange (Unit 2 — Asuka) */
  --eva02-red:    #cc2200;
  --eva02-orange: #ea580c;
  --eva02-hot:    #ff4400;

  /* NERV red (logo color) */
  --nerv-red:  #cc2200;
  --nerv-red2: #ff3300;

  /* UI signals */
  --green:  #4ade80;
  --yellow: #fbbf24;
  --red:    #f87171;
  --orange: #fb923c;
  --cyan:   #22d3ee;
  --gray:   #2a1a4a;
  --gray2:  #4a3a6a;

  --text:       #d4c8f0;
  --text-dim:   #6a5a8a;
  --text-bright:#f0ecff;

  --sidebar-w: 360px;
}

* { box-sizing: border-box; margin: 0; padding: 0; }

body {
  background: var(--bg);
  color: var(--text);
  font-family: 'Inter', sans-serif;
  min-height: 100vh;
  overflow-x: hidden;
  /* EVA hexgrid */
  background-image:
    url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='28' height='32'%3E%3Cpolygon points='14,1 26,8 26,24 14,31 2,24 2,8' fill='none' stroke='%231a1030' stroke-width='0.6'/%3E%3C/svg%3E");
  background-size: 28px 32px;
}

/* CRT scanline overlay */
body::after {
  content: '';
  position: fixed; inset: 0;
  pointer-events: none;
  background: repeating-linear-gradient(
    0deg,
    transparent,
    transparent 3px,
    rgba(109,40,217,0.025) 3px,
    rgba(109,40,217,0.025) 4px
  );
  z-index: 998;
}

/* Moving scan band */
body::before {
  content: '';
  position: fixed; left: 0; right: 0; height: 60px;
  pointer-events: none;
  background: linear-gradient(180deg, transparent, rgba(109,40,217,0.04) 50%, transparent);
  z-index: 997;
  animation: scanband 6s linear infinite;
}
@keyframes scanband {
  0%   { top: -60px; }
  100% { top: 100vh; }
}

/* ── NERV Logo ── */
.nerv-logo-header {
  width: 48px; height: 48px; flex-shrink: 0;
  filter: drop-shadow(0 0 8px rgba(204,34,0,0.6));
}
.nerv-logo-sm {
  width: 44px; height: 44px; flex-shrink: 0;
  filter: drop-shadow(0 0 6px rgba(204,34,0,0.5));
}

/* ── Layout ── */
.layout { display: flex; min-height: 100vh; }
.main   { flex: 1; min-width: 0; padding: 20px 24px; transition: margin-right .3s; }
.main.sidebar-open { margin-right: var(--sidebar-w); }

/* ── Header ── */
.header {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 24px; padding-bottom: 14px;
  border-bottom: 1px solid var(--border2);
  position: relative;
}
.header::after {
  content: '';
  position: absolute; bottom: -1px; left: 0; width: 200px; height: 1px;
  background: linear-gradient(90deg, var(--nerv-red), transparent);
}
.header-left { display: flex; align-items: center; gap: 14px; }

h1 {
  font-family: 'Orbitron', monospace;
  font-size: 17px; font-weight: 900;
  color: var(--text-bright);
  letter-spacing: 3px;
}
.subtitle {
  font-family: 'Share Tech Mono', monospace;
  font-size: 9px; color: var(--text-dim);
  letter-spacing: 2px; margin-top: 3px;
}

.header-stats { display: flex; align-items: center; gap: 20px; }
.hstat { text-align: center; }
.hstat-val {
  display: block;
  font-family: 'Orbitron', monospace; font-size: 18px; font-weight: 700;
  color: var(--text-bright); line-height: 1;
}
.hstat-val.eva-running { color: var(--yellow); }
.hstat-lbl {
  display: block;
  font-family: 'Share Tech Mono', monospace; font-size: 8px;
  color: var(--text-dim); letter-spacing: 1.5px; margin-top: 2px;
}

.refresh-btn {
  background: transparent;
  border: 1px solid var(--border2);
  color: var(--text-dim);
  padding: 5px 14px;
  font-family: 'Share Tech Mono', monospace; font-size: 9px; letter-spacing: 1.5px;
  cursor: pointer; text-transform: uppercase;
  clip-path: polygon(6px 0%,100% 0%,100% calc(100% - 6px),calc(100% - 6px) 100%,0 100%,0 6px);
  transition: all .2s;
}
.refresh-btn:hover {
  border-color: var(--nerv-red); color: var(--nerv-red);
  background: rgba(204,34,0,0.06);
}
.dispatch-btn {
  border-color: var(--cyan); color: var(--cyan);
}
.dispatch-btn:hover {
  border-color: var(--cyan); color: #0a0a0a;
  background: var(--cyan);
}

/* ── Section title ── */
.section-title {
  font-family: 'Share Tech Mono', monospace;
  font-size: 9px; color: var(--nerv-red);
  letter-spacing: 3px; margin-bottom: 12px;
  display: flex; align-items: center; gap: 8px;
}
.section-title::before { content: '//'; opacity: 0.5; }
.section-title::after  { content: ''; flex: 1; height: 1px; background: linear-gradient(90deg, var(--border2), transparent); }

/* ── Commander ── */
.commander-wrap { display: flex; gap: 14px; margin-bottom: 24px; align-items: stretch; }

.commander-card {
  background: linear-gradient(145deg, #0c0416, #120920);
  border: 1px solid var(--border2);
  border-left: 2px solid var(--nerv-red);
  padding: 20px 24px;
  display: flex; align-items: center; gap: 18px;
  flex: 0 0 220px;
  position: relative; overflow: hidden;
}
.commander-card::before {
  content: '';
  position: absolute; top: 0; right: 0; width: 80px; height: 80px;
  background: radial-gradient(circle at top right, rgba(204,34,0,0.07), transparent);
}
.commander-info { display: flex; flex-direction: column; gap: 6px; }
.commander-name {
  font-family: 'Orbitron', monospace;
  font-size: 22px; font-weight: 900;
  color: var(--text-bright); letter-spacing: 2px;
}
.commander-role {
  font-family: 'Share Tech Mono', monospace;
  font-size: 9px; color: var(--nerv-red);
  letter-spacing: 2.5px;
}
/* commander-stats removed */

.milestone-card {
  background: linear-gradient(145deg, #0c0416, #120920);
  border: 1px solid var(--border2);
  border-left: 2px solid var(--eva02-orange);
  padding: 14px 18px;
  flex: 1 1 0; min-width: 0;
  display: flex; flex-direction: column;
  position: relative; overflow: hidden;
}
.milestone-card::after {
  content: '';
  position: absolute; bottom: 0; right: 0; width: 100px; height: 100px;
  background: radial-gradient(circle at bottom right, rgba(234,88,12,0.05), transparent);
}
.milestone-card-title {
  font-family: 'Share Tech Mono', monospace;
  font-size: 9px; color: var(--eva02-orange);
  letter-spacing: 2.5px; margin-bottom: 10px; flex-shrink: 0;
}
.milestone-card-title::before { content: '> '; }
.milestone-card-title { cursor: pointer; user-select: none; }
.milestone-card-title.collapsed::before { content: '▶ '; }
.milestone-card-title:not(.collapsed)::before { content: '▼ '; }
@media (min-width: 641px) {
  .milestone-card-title::before { content: '> '; }
  .milestone-card-title.collapsed::before { content: '> '; }
}

.ms-list { list-style: none; display: grid; grid-template-columns: repeat(2,1fr); gap: 6px 20px; align-content: start; }
.ms-item { display: flex; align-items: flex-start; gap: 6px; min-width: 0; }
.ms-icon { font-size: 10px; flex-shrink: 0; line-height: 1.7; font-family: 'Share Tech Mono', monospace; }
.ms-text { flex: 1; font-size: 10px; color: var(--text-dim); line-height: 1.7; word-break: break-all; font-family: 'Share Tech Mono', monospace; }
.ms-empty { color: var(--gray2) !important; }

/* ── Workflow ── */
.workflow-card {
  background: linear-gradient(145deg, #0c0416, #120920);
  border: 1px solid var(--border2);
  border-left: 2px solid var(--eva01-purple);
  padding: 16px 20px;
  margin-bottom: 24px;
}
.wf-flow {
  display: flex; align-items: stretch; gap: 0;
  overflow-x: auto; margin-bottom: 10px;
}
.wf-node {
  background: rgba(0,0,0,0.4);
  border: 1px solid var(--border2);
  border-top: 2px solid var(--nc);
  padding: 12px 14px 10px;
  flex: 1; min-width: 90px;
  text-align: center;
  display: flex; flex-direction: column; align-items: center;
  transition: transform .15s, box-shadow .15s;
}
.wf-node:hover {
  transform: translateY(-2px);
  box-shadow: 0 4px 16px rgba(0,0,0,0.5);
}
.wf-icon  { font-size: 18px; line-height: 1; margin-bottom: 5px; }
.wf-label {
  font-family: 'Orbitron', monospace;
  font-size: 9px; font-weight: 700;
  color: var(--nc); letter-spacing: 1px;
  margin-bottom: 3px;
}
.wf-desc  {
  font-family: 'Share Tech Mono', monospace;
  font-size: 8px; color: var(--text-dim); letter-spacing: .5px;
}
.wf-arrow {
  padding: 0 5px; font-size: 18px;
  color: var(--eva01-purple); opacity: 0.35; flex-shrink: 0;
  align-self: center;
}
/* GOJO output sub-row */
.wf-gojo-row {
  display: flex; align-items: center; gap: 12px;
  padding: 7px 12px; margin-bottom: 10px;
  background: rgba(5,150,105,0.04);
  border: 1px solid rgba(5,150,105,0.15);
  border-left: 2px solid #059669;
}
.wf-gojo-label {
  font-family: 'Share Tech Mono', monospace;
  font-size: 8px; color: #059669; letter-spacing: 2px;
  flex-shrink: 0; opacity: 0.7; min-width: 90px;
}
.wf-gojo-badges {
  display: flex; gap: 6px; flex-wrap: wrap; flex: 1;
}
.wf-gojo-rule {
  font-family: 'Share Tech Mono', monospace;
  font-size: 8px; color: var(--text-dim); opacity: 0.5;
  flex-shrink: 0; letter-spacing: 0.5px;
  border-left: 1px solid rgba(255,255,255,0.08);
  padding-left: 10px;
}
.wf-gbadge {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 8px;
  border: 1px solid var(--bc);
  font-family: 'Share Tech Mono', monospace; font-size: 8px; color: var(--bc);
  background: rgba(0,0,0,0.2);
  clip-path: polygon(3px 0%,100% 0%,100% calc(100% - 3px),calc(100% - 3px) 100%,0 100%,0 3px);
  white-space: nowrap;
}

.wf-rules { display: flex; gap: 8px; flex-wrap: wrap; }
.wf-rule {
  display: flex; align-items: center; gap: 6px;
  padding: 5px 12px;
  background: rgba(0,0,0,0.3); border: 1px solid var(--border);
  font-family: 'Share Tech Mono', monospace; font-size: 9px; color: var(--text-dim);
  flex: 1; min-width: 180px;
}

/* ── Agent Grid ── */
.agents-grid      { display: grid; grid-template-columns: repeat(2,1fr); gap: 12px; margin-bottom: 12px; }
.agents-grid-row2 { display: grid; grid-template-columns: repeat(3,1fr); gap: 12px; margin-bottom: 24px; }

.agent-card {
  background: linear-gradient(145deg, #0c0816, #100c1c);
  border: 1px solid var(--border2);
  /* border-top set inline per agent */
  padding: 16px 18px;
  cursor: pointer;
  transition: transform .2s, box-shadow .2s;
  display: flex; flex-direction: column;
  min-height: 150px;
  position: relative; overflow: hidden;
  /* EVA terminal corner cut */
  clip-path: polygon(0 0, calc(100% - 14px) 0, 100% 14px, 100% 100%, 14px 100%, 0 calc(100% - 14px));
}
/* scan texture inside card */
.agent-card::before {
  content: '';
  position: absolute; inset: 0;
  background: repeating-linear-gradient(0deg, transparent, transparent 3px, rgba(109,40,217,0.015) 3px, rgba(109,40,217,0.015) 4px);
  pointer-events: none;
}
/* corner notch indicator */
.agent-card::after {
  content: '';
  position: absolute; top: 0; right: 0;
  width: 0; height: 0;
  border-style: solid; border-width: 0 14px 14px 0;
  border-color: transparent var(--agent-accent, var(--border2)) transparent transparent;
  opacity: 0.6;
}

.agent-card:hover {
  transform: translateY(-3px);
  box-shadow: 0 8px 28px rgba(0,0,0,0.6), 0 0 20px var(--agent-glow, transparent);
}
.agent-card.active {
  box-shadow: 0 0 0 1px var(--agent-accent, var(--cyan)), 0 0 24px var(--agent-glow, transparent) !important;
}

.agent-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 3px; flex-shrink: 0; }
.agent-emoji-name { display: flex; align-items: center; gap: 8px; }
.agent-emoji { font-size: 20px; line-height: 1; filter: drop-shadow(0 0 4px var(--agent-glow, transparent)); }
.agent-name  { font-family: 'Orbitron', monospace; font-size: 12px; font-weight: 700; color: var(--text-bright); letter-spacing: 1px; }

.status-dot  { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; animation: pulse-dot 2s ease-in-out infinite; }
@keyframes pulse-dot { 0%,100%{opacity:1;} 50%{opacity:.3;} }

.agent-role {
  font-family: 'Share Tech Mono', monospace;
  font-size: 9px; color: var(--agent-accent, var(--text-dim));
  letter-spacing: 1.5px; margin-bottom: 10px; flex-shrink: 0;
}

.agent-tasks-list { flex: 1; display: flex; flex-direction: column; gap: 5px; min-height: 0; overflow: hidden; }
.agent-task-item {
  display: flex; align-items: center; gap: 6px;
  padding: 4px 8px;
  background: rgba(0,0,0,0.35);
  border: 1px solid var(--border);
  border-left: 2px solid transparent;
}
.agent-task-dot   { width: 5px; height: 5px; border-radius: 50%; flex-shrink: 0; }
.agent-task-title { flex: 1; font-size: 10px; color: var(--text-dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: 'Share Tech Mono', monospace; }
.agent-task-time  { font-size: 9px; color: var(--gray2); flex-shrink: 0; margin-left: 4px; font-family: 'Share Tech Mono', monospace; }
.agent-task-empty { font-size: 9px; color: var(--gray2); padding: 4px 0; font-family: 'Share Tech Mono', monospace; font-style: italic; }

.agent-meta {
  display: flex; align-items: center; gap: 8px; margin-top: 10px;
  font-size: 9px; color: var(--gray2); flex-shrink: 0;
  padding-top: 8px; border-top: 1px solid var(--border);
  font-family: 'Share Tech Mono', monospace; letter-spacing: .5px;
}
.agent-meta .ml { margin-left: auto; }
.meta-tasks { color: var(--text-dim); }
.alert-badge { color: var(--red); font-size: 9px; }

/* ── Sidebar ── */
.sidebar {
  position: fixed; top: 0; right: 0; width: var(--sidebar-w); height: 100vh;
  background: linear-gradient(180deg, #060210, #0a0418);
  border-left: 1px solid var(--border2);
  z-index: 50; transform: translateX(100%); transition: transform .3s;
  overflow-y: auto; display: flex; flex-direction: column;
}
.sidebar.open { transform: translateX(0); }
.sidebar-header {
  padding: 18px 20px; border-bottom: 1px solid var(--border2);
  display: flex; align-items: center; justify-content: space-between;
  position: sticky; top: 0; background: #060210; z-index: 1;
}
.sidebar-agent-info { display: flex; align-items: center; gap: 10px; }
.sidebar-emoji { font-size: 22px; }
.sidebar-name  { font-family: 'Orbitron', monospace; font-size: 13px; font-weight: 700; color: var(--text-bright); letter-spacing: 1px; }
.sidebar-role  { font-family: 'Share Tech Mono', monospace; font-size: 9px; color: var(--text-dim); letter-spacing: 1.5px; margin-top: 2px; }
.sidebar-close { background: none; border: none; color: var(--gray2); font-size: 16px; cursor: pointer; font-family: 'Share Tech Mono', monospace; }
.sidebar-close:hover { color: var(--nerv-red); }
.sidebar-body { padding: 16px; flex: 1; }
.sidebar-section { margin-bottom: 18px; }
.sidebar-section-title {
  font-family: 'Share Tech Mono', monospace; font-size: 8px; color: var(--nerv-red);
  letter-spacing: 2.5px; margin-bottom: 10px; padding-bottom: 6px;
  border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 6px;
}
.sidebar-section-title::before { content: '//'; opacity: 0.5; }
.ability-tags { display: flex; flex-wrap: wrap; gap: 5px; }
.ability-tag {
  background: rgba(109,40,217,0.08); border: 1px solid var(--border2);
  padding: 3px 9px; font-size: 10px; color: var(--text-dim);
  font-family: 'Share Tech Mono', monospace;
  clip-path: polygon(4px 0%,100% 0%,100% calc(100% - 4px),calc(100% - 4px) 100%,0 100%,0 4px);
}
.milestone-list { list-style: none; }
.milestone-list li { padding: 6px 0; font-size: 10px; color: var(--text-dim); border-bottom: 1px solid var(--border); display: flex; align-items: flex-start; gap: 8px; font-family: 'Share Tech Mono', monospace; }
.milestone-list li::before { content: "▸"; color: var(--nerv-red); flex-shrink: 0; }
.recent-task-item {
  padding: 8px 10px; background: rgba(0,0,0,0.3); margin-bottom: 5px;
  cursor: pointer; border: 1px solid var(--border); border-left: 2px solid transparent;
  transition: border-color .15s;
}
.recent-task-item:hover { border-left-color: var(--nerv-red); background: rgba(204,34,0,0.04); }
.recent-task-id    { font-size: 9px; color: var(--gray2); font-family: 'Share Tech Mono', monospace; margin-bottom: 3px; }
.recent-task-title { font-size: 10px; line-height: 1.5; margin-bottom: 4px; }
.recent-task-meta  { display: flex; align-items: center; justify-content: space-between; }
.recent-task-time  { font-size: 9px; color: var(--gray2); font-family: 'Share Tech Mono', monospace; }

/* ── Tags ── */
.tag {
  display: inline-block; padding: 2px 8px;
  font-size: 8px; font-weight: 600; letter-spacing: 1px;
  font-family: 'Share Tech Mono', monospace; text-transform: uppercase;
  clip-path: polygon(4px 0%,100% 0%,100% calc(100% - 4px),calc(100% - 4px) 100%,0 100%,0 4px);
}
.tag.idle,.tag.waiting  { background: rgba(42,26,74,0.4);   color: var(--gray2); }
.tag.running            { background: rgba(251,191,36,0.12); color: var(--yellow); }
.tag.review             { background: rgba(234,88,12,0.12);  color: var(--orange); }
.tag.done               { background: rgba(74,222,128,0.1);  color: var(--green); }
.tag.qafailed           { background: rgba(248,113,113,0.12);color: var(--red); }
.tag.blocked            { background: rgba(204,34,0,0.12);   color: var(--nerv-red2); }

/* ── Modal ── */
.modal-overlay {
  display: none; position: fixed; inset: 0;
  background: rgba(0,0,0,.88); z-index: 100;
  align-items: center; justify-content: center;
  backdrop-filter: blur(3px);
}
.modal-overlay.open { display: flex; }
.modal {
  background: linear-gradient(145deg, #08031a, #0d0520);
  border: 1px solid var(--border2); border-top: 2px solid var(--nerv-red);
  padding: 24px; max-width: 600px; width: 90%; max-height: 80vh; overflow-y: auto;
  clip-path: polygon(0 0, calc(100% - 18px) 0, 100% 18px, 100% 100%, 18px 100%, 0 calc(100% - 18px));
}
.modal-header  { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 18px; }
.modal-title   { font-family: 'Orbitron', monospace; font-size: 13px; font-weight: 700; color: var(--text-bright); letter-spacing: 1px; flex: 1; margin-right: 12px; }
.modal-close   { background: none; border: none; color: var(--gray2); font-size: 16px; cursor: pointer; font-family: 'Share Tech Mono', monospace; }
.modal-close:hover { color: var(--nerv-red); }
.modal-field   { margin-bottom: 14px; }
.modal-label   { font-family: 'Share Tech Mono', monospace; font-size: 8px; color: var(--nerv-red); margin-bottom: 5px; letter-spacing: 2px; }
.modal-value   { font-size: 11px; line-height: 1.8; color: var(--text); font-family: 'Share Tech Mono', monospace; }

/* ── Scrollbar ── */
::-webkit-scrollbar { width: 3px; height: 3px; }
::-webkit-scrollbar-track { background: var(--bg); }
::-webkit-scrollbar-thumb { background: var(--border2); }
::-webkit-scrollbar-thumb:hover { background: var(--nerv-red); }

/* ── Responsive ── */
@media (max-width: 900px) {
  .agents-grid      { grid-template-columns: 1fr 1fr; }
  .agents-grid-row2 { grid-template-columns: 1fr 1fr 1fr; }
  .commander-wrap   { flex-direction: column; }
  .commander-card   { flex: none; }
  .ms-list          { grid-template-columns: 1fr; }
  .wf-flow          { gap: 0; }
  .header-stats     { gap: 10px; }
  .hstat-val        { font-size: 14px; }
}

@media (max-width: 640px) {
  /* Header: logo + title left, stats center, no reload */
  .header {
    flex-wrap: wrap; gap: 6px; padding: 8px 12px;
    margin-bottom: 14px;
  }
  .header-left { gap: 8px; }
  .nerv-logo-header { width: 32px; height: 32px; }
  h1 { font-size: 13px; letter-spacing: 2px; }
  .subtitle { display: none; }
  .header-stats { gap: 12px; flex: 1; justify-content: flex-end; }
  .hstat-val { font-size: 14px; }
  .hstat-lbl { font-size: 7px; letter-spacing: 1px; }
  .refresh-btn { display: none; }

  /* Main padding */
  .main { padding: 10px 12px; }

  /* Commander */
  .commander-wrap { flex-direction: column; }
  .commander-card { padding: 12px; flex: none; }
  .tyg-name { font-size: 26px; }
  .mission-log { padding: 12px; }
  .log-list { columns: 1 !important; }
  /* allow milestone-card to grow when expanded */
  .milestone-card { overflow: visible; flex: none; height: auto; }
  .commander-card { overflow: visible; }

  /* Workflow: nodes stack vertically, each as a horizontal row */
  .workflow-card { padding: 10px 12px; }
  .wf-flow { flex-direction: column; align-items: stretch; }
  .wf-node {
    flex-direction: row !important;
    align-items: center !important;
    text-align: left !important;
    padding: 9px 12px !important;
    min-width: unset !important;
    gap: 10px;
  }
  .wf-icon  { font-size: 16px !important; margin-bottom: 0 !important; flex-shrink: 0; }
  .wf-label { font-size: 9px !important; margin-bottom: 0 !important; text-align: left !important; }
  .wf-desc  { font-size: 8px !important; text-align: left !important; }
  /* GOJO badges: hide in mobile node row, already shown in wf-gojo-row below */
  .wf-gojo-badges { display: none !important; }
  .wf-arrow {
    content: '↓';
    writing-mode: horizontal-tb;
    transform: none;
    text-align: center; width: 100%;
    padding: 1px 0; font-size: 14px;
    display: block;
  }
  .wf-gojo-row { flex-wrap: wrap; gap: 5px; padding: 6px 10px; }
  .wf-gojo-label { width: 100%; margin-bottom: 2px; min-width: unset; }
  .wf-gojo-rule { display: none; }
  .wf-gojo-badges { flex-wrap: wrap; }
  .wf-rules { flex-direction: column; gap: 4px; }
  .wf-rule { min-width: unset; padding: 5px 10px; font-size: 8px; }

  /* Agent grids: all single column */
  .agents-grid,
  .agents-grid-row2 { grid-template-columns: 1fr; gap: 8px; }
  .agent-card { padding: 12px 14px; }

  /* Section titles */
  .section-title { font-size: 8px; margin-bottom: 8px; }

  /* Sidebar: full width overlay */
  .sidebar {
    width: 100% !important;
    right: -100% !important;
    border-left: none !important;
    border-top: 2px solid var(--nerv-red);
  }
  .sidebar.open { right: 0 !important; }
  .sb-caps { flex-wrap: wrap; gap: 5px; }
  .sb-cap { font-size: 8px; padding: 3px 8px; }
}
"""

JS = r"""
const tasks = __TASKS_JSON__;
const agentMeta = __AGENT_META_JSON__;

// Live clock
setInterval(() => {
  const el = document.getElementById('clock');
  if (el) el.textContent = new Date().toLocaleTimeString('zh-CN', {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
}, 1000);

function openSidebar(agentId) {
  const meta = agentMeta[agentId] || {};
  const card = document.querySelector('.agent-card[data-id="' + agentId + '"]');
  if (!card) return;
  document.getElementById('sb-emoji').textContent = card.dataset.emoji;
  document.getElementById('sb-name').textContent  = card.dataset.name;
  document.getElementById('sb-role').textContent  = card.dataset.role;
  const statusEl = document.getElementById('sb-status');
  statusEl.className = 'tag ' + card.dataset.status;
  statusEl.textContent = card.dataset.status;

  document.getElementById('sb-abilities').innerHTML =
    (meta.abilities||[]).map(a=>'<span class="ability-tag">'+a+'</span>').join('') ||
    '<span style="color:var(--gray2);font-size:10px;font-family:monospace">// NONE</span>';

  document.getElementById('sb-milestones').innerHTML =
    (meta.milestones||[]).map(m=>'<li>'+m+'</li>').join('') ||
    '<li style="color:var(--gray2)">// NONE</li>';

  const agentTasks = tasks.filter(t=>t.assigned_to===agentId).slice(0,10);
  document.getElementById('sb-recent-tasks').innerHTML = agentTasks.length
    ? agentTasks.map(t=>{
        const tid = t.task_id||'';
        const upd = t.updated_at ? t.updated_at.substring(0,16).replace('T',' ') : '';
        return '<div class="recent-task-item" onclick="openTask(\''+tid.replace(/'/g,"\\'")+'\')"><div class="recent-task-id">'+tid.substring(0,34)+'</div><div class="recent-task-title">'+(t.title||tid).substring(0,60)+'</div><div class="recent-task-meta"><span class="tag '+t.status+'">'+t.status+'</span><span class="recent-task-time">'+upd+'</span></div></div>';
      }).join('')
    : '<div style="font-size:10px;color:var(--gray2);font-family:monospace">// NO RECORDS</div>';

  document.querySelectorAll('.agent-card').forEach(c=>c.classList.remove('active'));
  card.classList.add('active');
  document.getElementById('sidebar').classList.add('open');
  document.getElementById('main').classList.add('sidebar-open');
}

function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('main').classList.remove('sidebar-open');
  document.querySelectorAll('.agent-card').forEach(c=>c.classList.remove('active'));
}

function openTask(taskId) {
  const t = tasks.find(x=>x.task_id===taskId);
  if (!t) return;
  document.getElementById('modal-title').textContent = t.title || t.task_id;
  document.getElementById('modal-body').innerHTML =
    field('TASK ID', '<span style="font-size:10px;color:var(--cyan)">'+t.task_id+'</span>') +
    field('STATUS', '<span class="tag '+t.status+'">'+t.status+'</span>') +
    field('ASSIGNED → NEXT', h(t.assigned_to)+' → '+h(t.next_step||'—')) +
    field('INPUT', h(t.input_summary||'—')) +
    field('OUTPUT', h(t.output_summary||'—')) +
    field('TIMELINE', h(t.created_at||'')+'  →  '+h(t.updated_at||'')) +
    (t.review_round>0 ? field('REVIEW ROUNDS', String(t.review_round)) : '');
  document.getElementById('modal').classList.add('open');
}

function field(label, value) {
  return '<div class="modal-field"><div class="modal-label">'+label+'</div><div class="modal-value">'+value+'</div></div>';
}
function h(s){ return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

function closeModal(e) {
  if (e.target.id==='modal') document.getElementById('modal').classList.remove('open');
}

// Mission log toggle
function toggleMissionLog(titleEl) {
  const list = document.getElementById('mission-log-list');
  if (!list) return;
  const collapsed = list.style.display === 'none';
  list.style.display = collapsed ? '' : 'none';
  titleEl.classList.toggle('collapsed', !collapsed);
}
// On mobile, collapse mission log by default
function initMissionLog() {
  if (window.innerWidth <= 640) {
    const list = document.getElementById('mission-log-list');
    const title = document.querySelector('.milestone-card-title');
    if (list && title) {
      list.style.display = 'none';
      title.classList.add('collapsed');
    }
  }
}
initMissionLog();
window.addEventListener('resize', () => {
  const list = document.getElementById('mission-log-list');
  if (!list) return;
  if (window.innerWidth > 640) {
    list.style.display = '';
    document.querySelector('.milestone-card-title')?.classList.remove('collapsed');
  }
});

// Mobile: swap › arrows to ↓
function adaptArrows() {
  const arrows = document.querySelectorAll('.wf-arrow');
  const mobile = window.innerWidth <= 640;
  arrows.forEach(a => { a.textContent = mobile ? '↓' : '›'; });
}
adaptArrows();
window.addEventListener('resize', adaptArrows);

// Auto-reload every 30s
setTimeout(()=>location.reload(), 30000);

// ── Dispatch Modal ──────────────────────────────────────────
let _dispatchMode = 'structured'; // 'structured' | 'nl'

function openDispatch() {
  _dispatchMode = 'structured';
  document.getElementById('dispatch-modal').classList.add('open');
  document.getElementById('dm-task-id').value = 'task_' + Date.now();
  document.getElementById('dm-agent').value = 'kira';
  document.getElementById('dm-title').value = '';
  document.getElementById('dm-input').value = '';
  document.getElementById('dm-next').value = 'tyg';
  document.getElementById('dm-nl-input') && (document.getElementById('dm-nl-input').value = '');
  document.getElementById('dm-result').textContent = '';
  document.getElementById('dm-structured-fields').style.display = '';
  document.getElementById('dm-nl-fields') && (document.getElementById('dm-nl-fields').style.display = 'none');
  document.getElementById('dm-mode-toggle') && (document.getElementById('dm-mode-toggle').textContent = '切换自然语言模式');
  document.getElementById('dm-title').focus();
}
function closeDispatch(e) {
  if (!e || e.target.id === 'dispatch-modal') {
    document.getElementById('dispatch-modal').classList.remove('open');
  }
}
function toggleDispatchMode() {
  _dispatchMode = _dispatchMode === 'structured' ? 'nl' : 'structured';
  const isNl = _dispatchMode === 'nl';
  document.getElementById('dm-structured-fields').style.display = isNl ? 'none' : '';
  const nlFields = document.getElementById('dm-nl-fields');
  if (nlFields) nlFields.style.display = isNl ? '' : 'none';
  const toggle = document.getElementById('dm-mode-toggle');
  if (toggle) toggle.textContent = isNl ? '切换结构化模式' : '切换自然语言模式';
  if (isNl) {
    document.getElementById('dm-nl-input') && document.getElementById('dm-nl-input').focus();
  }
}
async function submitDispatch(e) {
  e.preventDefault();
  const btn = document.getElementById('dm-submit');
  btn.disabled = true; btn.textContent = 'Dispatching...';
  const resEl = document.getElementById('dm-result');

  try {
    if (_dispatchMode === 'nl') {
      // Natural language mode: send to tyg via configured channel
      const nlText = (document.getElementById('dm-nl-input') || {value:''}).value.trim();
      if (!nlText) { resEl.innerHTML = '<span style="color:var(--red)">❌ Please enter a request</span>'; btn.disabled=false; btn.textContent='DISPATCH'; return; }
      const r = await fetch('/api/dispatch/nl', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ request: nlText, task_id: 'nl_' + Date.now() })
      });
      const d = await r.json();
      if (r.ok) {
        resEl.innerHTML = '<span style="color:var(--green)">✅ Request sent via ' + (d.channel||'feishu') + '</span>';
        setTimeout(() => closeDispatch(), 1800);
      } else {
        resEl.innerHTML = '<span style="color:var(--red)">❌ ' + (d.error || 'Unknown error') + '</span>';
      }
    } else {
      // Structured mode: register task in DB
      const body = {
        task_id:       document.getElementById('dm-task-id').value.trim(),
        assigned_to:   document.getElementById('dm-agent').value,
        title:         document.getElementById('dm-title').value.trim(),
        input_summary: document.getElementById('dm-input').value.trim(),
        next_step:     document.getElementById('dm-next').value,
      };
      const r = await fetch('/api/task/new', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
      });
      const d = await r.json();
      if (r.ok) {
        resEl.innerHTML = '<span style="color:var(--green)">✅ Task registered: ' + body.task_id + '</span>';
        // Update in-memory tasks from fresh server data (no reload needed)
        if (d.data && d.data.tasks) {
          tasks.length = 0;
          d.data.tasks.forEach(t => tasks.push(t));
        }
        setTimeout(() => { closeDispatch(); location.reload(); }, 1200);
      } else {
        resEl.innerHTML = '<span style="color:var(--red)">❌ ' + (d.error || 'Unknown error') + '</span>';
      }
    }
  } catch(err) {
    resEl.innerHTML = '<span style="color:var(--red)">❌ Network error: ' + err + '</span>';
  }
  btn.disabled = false; btn.textContent = 'DISPATCH';
}
"""

# ── HTTP Server ───────────────────────────────────────────────
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args): pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path == "/api/version":
            import os as _os
            mtime = _os.path.getmtime(_os.path.abspath(__file__))
            self._json(200, {"mtime": mtime})
            return

        if self.path == "/api/data":
            agents, tasks, milestones = get_cached_data()
            self._json(200, {"agents": agents, "tasks": tasks, "milestones": milestones})
            return

        agents, tasks, milestones = get_cached_data()
        html = build_page(agents, tasks, milestones).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html)

    def do_POST(self):
        try:
            body = self._read_body()
        except Exception as e:
            self._json(400, {"error": f"Invalid JSON: {e}"}); return

        # ── POST /api/task/new ─────────────────────────────────
        # Create a new task (status: waiting)
        # Body: { task_id, assigned_to, title, input_summary, next_step }
        if self.path == "/api/task/new":
            required = ["task_id", "assigned_to", "title"]
            missing = [k for k in required if not body.get(k)]
            if missing:
                self._json(400, {"error": f"Missing fields: {missing}"}); return
            try:
                import sys as _sys
                _sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
                import db as _db
                _db.task_new(
                    task_id     = body["task_id"],
                    assigned_to = body["assigned_to"],
                    title       = body["title"],
                    input_summary = body.get("input_summary", ""),
                    next_step   = body.get("next_step", "tyg"),
                )
                _refresh_cache()
                agents, tasks, milestones = get_cached_data()
                self._json(201, {"ok": True, "task_id": body["task_id"],
                                 "data": {"agents": agents, "tasks": tasks, "milestones": milestones}})
            except Exception as e:
                self._json(500, {"error": str(e)})
            return

        # ── POST /api/task/cancel ──────────────────────────────
        # Cancel a task
        # Body: { task_id, reason? }
        if self.path == "/api/task/cancel":
            task_id = body.get("task_id")
            if not task_id:
                self._json(400, {"error": "Missing task_id"}); return
            try:
                import sys as _sys
                _sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
                import db as _db
                task = _db.task_get(task_id)
                if not task:
                    self._json(404, {"error": f"Task not found: {task_id}"}); return
                if task["status"] in ("done", "qafailed", "cancelled"):
                    self._json(409, {"error": f"Task already in terminal state: {task['status']}"}); return
                reason = body.get("reason", "cancelled via dashboard")
                _db.task_update(task_id, "cancelled", reason)
                _refresh_cache()
                self._json(200, {"ok": True, "task_id": task_id, "status": "cancelled"})
            except Exception as e:
                self._json(500, {"error": str(e)})
            return

        # ── POST /api/agent/status ─────────────────────────────
        # Update agent status manually (idle / busy / offline)
        # Body: { agent_id, status, last_task? }
        if self.path == "/api/agent/status":
            agent_id = body.get("agent_id")
            status   = body.get("status")
            VALID_STATUSES = ("idle", "busy", "offline")
            if not agent_id or not status:
                self._json(400, {"error": "Missing agent_id or status"}); return
            if status not in VALID_STATUSES:
                self._json(400, {"error": f"status must be one of: {VALID_STATUSES}"}); return
            try:
                import sys as _sys
                _sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
                import db as _db
                _db.agent_update(agent_id, status=status, last_task=body.get("last_task"))
                _refresh_cache()
                self._json(200, {"ok": True, "agent_id": agent_id, "status": status})
            except Exception as e:
                self._json(500, {"error": str(e)})
            return

        # ── POST /api/dispatch/nl ──────────────────────────────
        # Natural-language dispatch: forward the user's request to tyg
        # Body: { task_id, request }
        if self.path == "/api/dispatch/nl":
            req_text = body.get("request", "").strip()
            task_id  = body.get("task_id", "")
            if not req_text:
                self._json(400, {"error": "Missing request"}); return
            try:
                channel = DISPATCH_CHANNEL
                target  = DISPATCH_TARGET
                msg = f"【新任务请求】{task_id}\n{req_text}"
                _send_to_openclaw(channel, target, msg)
                self._json(200, {"ok": True, "channel": channel})
            except Exception as e:
                self._json(500, {"error": str(e)})
            return

        # ── POST /api/dispatch/send ────────────────────────────
        # Send task instruction to a specific agent after pipeline task is created
        # Body: { agent, task_id, title, input, pipeline, next_step }
        if self.path == "/api/dispatch/send":
            agent    = body.get("agent", "")
            task_id  = body.get("task_id", "")
            title    = body.get("title", "")
            inp      = body.get("input", "")
            pipeline = body.get("pipeline", "")
            next_step = body.get("next_step", "tyg")
            if not agent:
                self._json(400, {"error": "Missing agent"}); return
            try:
                session_key = f"agent:{agent}:main"
                msg = (
                    f"【任务派发】task_id: {task_id}\n"
                    f"标题: {title}\n"
                    f"需求: {inp}\n"
                    f"流水线: {pipeline}\n"
                    f"next_step: {next_step}"
                )
                _send_to_openclaw("openclaw", session_key, msg)
                self._json(200, {"ok": True})
            except Exception as e:
                self._json(500, {"error": str(e)})
            return

        self._json(404, {"error": f"Unknown endpoint: {self.path}"})


if __name__ == "__main__":
    # Warm up cache in background (non-blocking start)
    t = threading.Thread(target=_refresh_cache_loop, daemon=True)
    t.start()
    server = http.server.HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"NERV Dashboard  →  http://0.0.0.0:{PORT}")
    print(f"API endpoints:")
    print(f"  GET  /api/data")
    print(f"  GET  /api/version")
    print(f"  POST /api/task/new")
    print(f"  POST /api/task/cancel")
    print(f"  POST /api/agent/status")
    print(f"  POST /api/dispatch/nl      (DISPATCH_CHANNEL={DISPATCH_CHANNEL})")
    print(f"  POST /api/dispatch/send")
    server.serve_forever()
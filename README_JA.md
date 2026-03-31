# NERV — OpenClaw マルチエージェント・オーケストレーション

> お気に入りのアニメキャラクターで、自分だけの AI チームを作ろう。

[![OpenClaw Required](https://img.shields.io/badge/OpenClaw-Required-blue?style=flat-square)](https://openclaw.ai)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Agents](https://img.shields.io/badge/Agents-6_Specialized-8B5CF6?style=flat-square)]()
[![Dashboard](https://img.shields.io/badge/Dashboard-Real--time-F59E0B?style=flat-square)]()
[![Backend](https://img.shields.io/badge/Backend-SQLite_%2F_Supabase-EC4899?style=flat-square)]()
[![License](https://img.shields.io/badge/License-MIT-22C55E?style=flat-square)]()

[🚀 クイックスタート](#-クイックスタート) · [🏗 アーキテクチャ](#-アーキテクチャ) · [👥 チームメンバー](#-チームメンバー) · [📋 ダッシュボード](#-ダッシュボード) · [📚 ドキュメント](docs/) · [中文](README.md) · [English](README_EN.md)

---

ほとんどのマルチエージェントフレームワークには共通の問題があります：**結果を信頼できない**。エージェントはタスクを完了して引き渡しますが、品質チェックがありません。何か問題があっても、どのステップで発生したか分かりません。

NERV のアプローチ：**すべてのタスク結果は、専任の QA エージェント（Gojo）の審査を通過しなければ完了とみなされません。** Gojo が不合格にすると、タスクは修正依頼として差し戻されます（最大 3 ラウンド）。3 回失敗すると、あなたに通知して判断を仰ぎます。ヘルスモニタリングと自動再dispatch により、セッションがクラッシュしても自動回復します。

6 つの役割。あなたが名前と個性を与える。彼らが仕事をする。

---

## 🚀 クイックスタート

```bash
git clone https://github.com/Ayanami11y/nerv-multi-agent.git
cd nerv-multi-agent
chmod +x install.sh && ./install.sh
```

`install.sh` が自動実行すること：
- ✅ Python 3.8+ の確認
- ✅ テンプレートから `.env` を生成
- ✅ SQLite データベースをデフォルトエージェントで初期化
- ✅ OpenClaw エージェント設定ガイドを出力
- ✅ スモークテスト実行

ダッシュボードを起動：

```bash
source .env
python3 dashboard/server.py
# → http://localhost:7878
```

---

## 🏗 アーキテクチャ

```
                        ┌──────────────────┐
                        │      あなた        │
                        └────────┬─────────┘
                                 │ 指示
                                 ▼
                        ┌──────────────────┐
                        │ tyg · オーケストレーター│
                        │ 分解・派遣・監視   │
                        └──┬───┬────┬───┬──┘
                           │   │    │   │
              ┌────────────┘   │    │   └────────────┐
              ▼                ▼    ▼                 ▼
        ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐
        │  Kira    │  │  Asuka   │  │   Rei    │  │    L     │
        │データ分析 │  │  調査    │  │  執筆    │  │コード設計 │
        └────┬─────┘  └────┬─────┘  └────┬─────┘  └────┬─────┘
             └──────────────┴──────────────┴──────────────┘
                                    │
                      agent_workflow.py done
                                    ▼
                        ┌──────────────────┐
                        │  Gojo · QA レビュアー│
                        │ 承認 → ルーティング │
                        │ 差し戻し(≤3回) → 修正│
                        │ 失敗 → エスカレーション│
                        └──────────────────┘
```

### タスクの状態遷移

```
waiting ──► running ──► review ──► done ✅
                           │
                   Gojo 差し戻し（≤3ラウンド）
                           │
                        running（retry）
                           │
                   Gojo 差し戻し（4回目）
                           │
                        qafailed 🚨
```

その他の状態：`cancelled`（オーケストレーターが中止）· `blocked`（ヘルスチェックが諦めた）

すべての遷移は `db.py` で検証されます。不正なジャンプは拒否されます。

---

## 👥 チームメンバー

| Agent | 役割 | 個性 |
|-------|------|------|
| **Kira** | データアナリスト | 冷静かつ精確。すべての数値に出典が必要。 |
| **Asuka** | リサーチャー | 強引だが徹底的。タスクを中途半端に終わらせない。 |
| **Rei** | ライター | 静か、無駄なし。すべての対外文書はReiを通る。 |
| **L** | エンジニア | 沈着、核心を突く。設計が承認されるまでコードを書かない。 |
| **Gojo** | QAレビュアー | 自信家、高い基準。「すみません、これは不十分です。やり直してください。」 |
| **tyg** | オーケストレーター | あなた、またはあなたの代わりに行動するエージェント。 |

各エージェントには `SOUL.md`（`prompts/agents/` 内）があります。OpenClaw の System Prompt として読み込んでください。
ペルソナは飾りではありません——長いタスクやコンテキストリセット後でも一貫した動作を生み出します。

---

## 📋 ダッシュボード

純粋な Python（`dashboard/server.py`、約 1200 行）。Node、npm、ビルドステップは不要。

**機能：**
- タスクボード：ステータス別列表示、検索・フィルター
- エージェントステータスカード：リアルタイム idle / busy / offline
- レビューラウンド追跡：各タスクが何回 QA サイクルを経たか
- タイムライン：完全なタスクフロー履歴
- 30 秒ごとの自動更新
- **＋ DISPATCH ボタン**：UI から直接タスクを登録できるフォーム付きモーダル

```bash
source .env
NERV_PORT=8080 python3 dashboard/server.py
```

### HTTP API

同じポートで REST API も提供：

| メソッド | パス | 説明 |
|---------|------|------|
| `GET` | `/api/data` | agents + tasks + milestones を取得 |
| `POST` | `/api/task/new` | 新規タスク登録（status: waiting） |
| `POST` | `/api/task/cancel` | タスクをキャンセル |
| `POST` | `/api/agent/status` | エージェント状態を手動リセット |

詳細：[docs/api.md](docs/api.md)

---

## 🗄 データベースバックエンド

### SQLite（デフォルト、ゼロ設定）

すぐに使えます。データベースは `scripts/nerv.db` に保存。

```bash
python3 scripts/db.py init
python3 scripts/db.py agent list
python3 scripts/db.py task list --status running
```

### Supabase（マルチマシン共有）

`.env` に設定：
```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-anon-key
```

同じコードで自動的にバックエンドが切り替わります。CREATE TABLE SQL は [docs/setup.md](docs/setup.md) を参照。

---

## 📁 ディレクトリ構成

```
nerv-multi-agent/
├── install.sh                   ← ワンショットインストール
├── .env.example                 ← 設定テンプレート
├── scripts/
│   ├── db.py                    ← データアクセス層（SQLite / Supabase）
│   ├── db.sh                    ← シェルラッパー
│   ├── dispatch_task.sh         ← タスク派遣
│   ├── agent_workflow.py        ← エージェントライフサイクル
│   ├── gojo_workflow.py         ← QAライフサイクル
│   └── agent_health_check.sh   ← ヘルス監視
├── dashboard/
│   └── server.py                ← リアルタイムダッシュボード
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

## 必要要件

- [OpenClaw](https://openclaw.ai)（名前付きエージェント設定済み）
- Python 3.8+
- Bash
- SQLite（Python 標準ライブラリ）**または** Supabase

npm 不要。Docker 不要。ビルドステップ不要。

---

## ライセンス

MIT

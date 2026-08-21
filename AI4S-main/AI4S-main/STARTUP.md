# 服务运行手册（STARTUP + SGLANG + SERVICES 三合一）

> 本文档整合原 STARTUP / SGLANG / SERVICES 三份文档，避免信息分散。按需跳读：
>
> | 章节 | 内容 | 读者 |
> |---|---|---|
> | **Part 1 端到端启动流程** | 架构图 + 三种部署形态 + 调用链 + 故障排查 | 新人 / 运维 |
> | **Part 2 sglang 调用速查** | GPU / Mac-Metal / CPU / 远程 四路径指令 | 选 LLM 后端的工程师 |
> | **Part 3 服务详细手册** | nanobot 配置 + LCA 脚本 + skill 手动测试 | 操作 nanobot / 调试 |
>
> 配套：[`deploy/README.md`](deploy/README.md) + [`deploy/env.example`](deploy/env.example) + [`CLAUDE.md`](CLAUDE.md) + [`CODE_STRUCTURE.md`](CODE_STRUCTURE.md)。

---

## 0. 端到端架构图

```
                          ┌─────────────────────────────────────┐
                          │   用户浏览器（nanobot 官方 WebUI）  │
                          │   http://127.0.0.1:8765              │
                          └────────────────┬────────────────────┘
                                           │ WebSocket（bootstrapSecret）
                                           ▼
                          ┌─────────────────────────────────────┐
                          │   nanobot gateway（HTTP 18790 /     │
                          │   WS 8765 同口）                     │
                          │   ~/.nanobot-venv/bin/nanobot webui │
                          └────────────────┬────────────────────┘
                                           │ agent 主循环
                                           ▼
        ┌──────────────────────────────────────────────────────────────────┐
        │  nanobot agent + 3 个自研 skill（deploy/nanobot_workspace/skills/）：    │
        │                                                                  │
        │   ① ev-charging-recommend  → ev_charging/skills/nanobot_ev_       │
        │      │                         recommend.py                       │
        │      │                       → 充电站 POI（OCM/高德）             │
        │                                                                  │
        │   ② carbon-points          → ev_charging/skills/nanobot_carbon_   │
        │      │                         points.py                         │
        │      │                       → PointsLedger / CreditContract     │
        │                                                                  │
        │   ③ carbon-verify          → ev_charging/skills/nanobot_carbon_   │
        │                                verify.py                         │
        │                              → verify_chain_file / ZK 断言        │
        │                              → run_lca_accounting_v5             │
        └────┬─────────────────────────────────┬───────────────────────────┘
             │ 「推荐路径」直达                 │ 「对话路径」经 LLM
             ▼                                 ▼
   ┌─────────────────────┐         ┌─────────────────────────────────┐
   │ carbon-api 服务     │         │ Orchestrator（recsys/agents/）  │
   │ scripts/carbon_api_ │         │  ├─ IntentParser  ─┐            │
   │ server.py :8080     │         │  ├─ Narrator       ├─→ LLMClient │
   │                     │         │  └─ ProactiveEngine┘            │
   │ • /api/carbon/*     │         └────────────┬────────────────────┘
   │ • /api/trip/complete│                      │ OpenAI /v1/chat
   │ • /api/tts /api/stt │                      ▼
   │ • /healthz          │         ┌─────────────────────────────────┐
   └──────────┬──────────┘         │ sglang 推理服务 :30000          │
              │                    │ • Qwen/Qwen3.5-9B（Linux GPU） │
              │                    │ • / mock_sglang_server.py      │
              │                    │   （macOS / 无 CUDA 降级）      │
              ▼                    └─────────────────────────────────┘
   ┌─────────────────────────────────────────────────────────────────┐
   │  业务模块层（已被 benchmark 覆盖，详见 docs/task3_subtask12_     │
   │  benchmark_report.md）：                                         │
   │  • carbon_trust/{engine, trust, credit}/  ← 子任务一             │
   │  • ev_charging/recsys/{optimizer, scoring, ci_forecast, ...}     │
   │    ← 子任务二                                                    │
   │  • infrastructure/{api, data_sources, core}/                     │
   └─────────────────────────────────────────────────────────────────┘
```

**关键点**：sglang **不直接调业务模块**——它是纯 LLM 推理服务。业务模块被 nanobot 的 3 个 skill 和 carbon-api 直接调用。`mock_sglang_server.py` 是 sglang 的本地降级替代，会调用业务模块（grading/optimizer/scoring）做规则化回复。

---

## 1. 三种部署形态

| 形态 | sglang | nanobot | 用途 |
|---|---|---|---|
| **A. Linux GPU 服务器** | 真实 Qwen3.5-9B（CUDA） | 真实 nanobot 网关 | 生产 / 演示 |
| **B. Mac 本机（无 CUDA）** | `mock_sglang_server.py`（规则 + 工具调用直通） | 真实 nanobot 网关 | 开发 / 演示 |
| **C. 远程 sglang + Mac nanobot** | SSH 隧道指向远程 GPU | 真实 nanobot 网关 | 开发机用远程算力 |

下方流程同时给出 A / B 两种形态命令。C 形态 = A 的 sglang 部分 + B 的 nanobot 部分 + `SGLANG_BASE_URL` 指向远程。

---

## 2. 端到端启动顺序（Linux GPU 形态 A）

> **前置**：Ubuntu 20.04+，python3 ≥ 3.10，NVIDIA 驱动 + CUDA（`nvidia-smi` 正常），磁盘 ≥ 30 GB。仓库已克隆到 `/root/AI4S`（可经 `AI4S_ROOT` 覆盖）。

### Step 1 — 安装 sglang + 下载模型

```bash
bash deploy/setup_sglang.sh
# → clone sglang 至 ~/sglang
# → pip install -e sglang/python[all]
# → modelscope 下载 Qwen/Qwen3.5-9B 至 ~/.cache/modelscope/models/
```

可覆盖：`SGLANG_REPO`、`SGLANG_DIR`、`MODEL_ID`、`MODEL_CACHE`。

### Step 2 — 启动 sglang 推理服务（:30000）

```bash
bash deploy/start_sglang.sh             # 启动 + 健康检查
bash deploy/start_sglang.sh status      # /health + /v1/models
bash deploy/start_sglang.sh stop        # kill PID
```

日志：`/tmp/sglang_server.log` ｜ PID：`/tmp/sglang_server.pid`

### Step 3 — 安装 + 配置碳积分 API（:8080）

```bash
bash deploy/setup_carbon_api.sh
# → 创建/复用 .venv，pip install -r requirements.txt（含 certifi / cryptography）
# → 生成 env.secrets（LCA_SIGNING_KEY 64 hex；chmod 600；已 gitignore）
# → 首次拷贝 deploy/env.example → env.local
# → 切 PKI 后端：LCA_SIG_BACKEND=pki bash deploy/setup_carbon_api.sh

bash deploy/start_carbon_api.sh         # 启动 + 30s /healthz 检查
bash deploy/start_carbon_api.sh status
bash deploy/start_carbon_api.sh stop
```

切 PKI / Fabric 后端：编辑 `env.local` 设 `LCA_SIG_BACKEND=pki`、`LEDGER_BACKEND=fabric`，重跑 `setup_carbon_api.sh`。

systemd 生产部署：参考 `deploy/README.md` 第 6A.3 节，`sed` 替换 `deploy/carbon-api.service` 占位符后 `systemctl enable --now carbon-api`。

### Step 4 — 安装 nanobot + 装载 workspace

```bash
bash deploy/setup_nanobot.sh
# → 创建 ~/.nanobot-venv（与 sglang 依赖隔离）
# → pip install nanobot-ai
# → 由 nanobot_config.template.json 生成 ~/.nanobot/config.json
#     provider=custom, apiBase=${SGLANG_BASE_URL}/v1
#     extraBody={"chat_template_kwargs":{"enable_thinking":false}}
# → 自动调 scripts/install_nanobot_workspace.sh 装载 3 个自研 skill：
#     ~/.nanobot/workspace/skills/
#       ├─ ev-charging-recommend/   ← 推荐充电站
#       ├─ carbon-points/           ← 碳积分查询 / 兑换
#       └─ carbon-verify/           ← 碳追溯 / ZK 证明 / LCA 重算
```

可覆盖：`AI4S_ROOT`、`AI4S_PYTHON`。

### Step 5 — 启动 nanobot 网关 + 官方 WebUI（:8765）

```bash
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background
curl http://127.0.0.1:18790/health      # 网关健康检查
```

### Step 6 — 浏览器访问

```
http://<服务器IP>:8765/#/?bootstrapSecret=<token>
```

`bootstrapSecret` = `channels.websocket.token`，默认 `ai4s-local-dev`（见 `setup_nanobot.sh` 的 `NANOBOT_WS_TOKEN`）。

### Step 7 — 端到端验证（3 步）

```bash
# 7a. sglang 健康
curl http://127.0.0.1:30000/health
curl http://127.0.0.1:30000/v1/models | jq '.data[0].id'   # → "Qwen/Qwen3.5-9B"

# 7b. carbon-api 健康 + 碳积分查询
curl http://127.0.0.1:8080/healthz
curl 'http://127.0.0.1:8080/api/carbon/summary?user=demo_user'

# 7c. nanobot skill 链路（agent 自动选 skill 调）
~/.nanobot-venv/bin/nanobot agent \
  -m "从浦东机场到虹桥机场，电量40%，哪里充电" --logs
# 期望日志：intent_parser → rank_stations → narrate → 回答含充电站卡片
```

### Step 8（可选） — WebUI 定制构建

```bash
bash deploy/build_nanobot_webui.sh
# → clone/fetch nanobot 源码 v0.3.0
# → 复制 deploy/webui_overlay/ 下 6 个新组件
# → 应用 deploy/webui_patches/ 25 处编辑
# → npm run build → 替换安装包内 dist
pkill -f 'nanobot webui' || true
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background
```

升级 nanobot 版本时重放：`NANOBOT_TAG=v0.4.0 bash deploy/build_nanobot_webui.sh`

---

## 3. 端到端启动顺序（Mac 本机形态 B）

> **前置**：macOS Apple Silicon，正常 shell（非 sudo），磁盘 ≥ 10 GB。

```bash
# Step 1+2: 用本地 mock stack 替代真实 sglang
bash deploy/start_mock_stack.sh
# → 启动 mlx_lm.server :30001（本地 Qwen2.5-7B-Instruct-4bit）
# → 启动 mock_sglang_server.py :30000（规则 + 透传到 mlx_lm）
# → 自动设 SGLANG_BASE_URL=http://127.0.0.1:30000
bash deploy/start_mock_stack.sh status

# Step 3: 碳积分 API
bash deploy/setup_carbon_api.sh && bash deploy/start_carbon_api.sh

# Step 4+5: nanobot（同 Linux 形态）
bash deploy/setup_nanobot.sh
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background

# 浏览器
open 'http://127.0.0.1:8765/#/?bootstrapSecret=ai4s-local-dev'
```

---

## 4. 服务端口与依赖关系

```
            ┌─────────────────────────────────────────┐
            │  用户浏览器（输入对话）                  │
            └────────────────┬────────────────────────┘
                             │
            ┌────────────────┴────────────────────────┐
            │  nanobot WebUI :8765（WS+HTTP 同口）     │
            └────────────────┬────────────────────────┘
                             │
            ┌────────────────┴────────────────────────┐
            │  nanobot gateway :18790（HTTP API）      │
            └────────────────┬────────────────────────┘
                             │
        ┌────────────────────┼─────────────────────┐
        ▼                    ▼                     ▼
┌────────────────┐  ┌─────────────────┐  ┌──────────────────┐
│ sglang :30000  │  │ carbon-api :8080│  │ mock_sglang（B） │
│ (OpenAI /v1)   │  │ (FastAPI)       │  │ = :30000 降级    │
└────────────────┘  └─────────────────┘  └──────────────────┘
```

| 服务 | 端口 | 健康检查 | 启动脚本 |
|---|---|---|---|
| sglang（真实） | 30000 | `curl localhost:30000/health` | `deploy/start_sglang.sh` |
| mock sglang + mlx_lm | 30000 / 30001 | `curl localhost:30000/health` | `deploy/start_mock_stack.sh` |
| carbon-api（FastAPI） | 8080 | `curl 127.0.0.1:8080/healthz` | `deploy/start_carbon_api.sh` |
| nanobot gateway（HTTP） | 18790 | `curl 127.0.0.1:18790/health` | `nanobot webui`（同进程） |
| nanobot WebUI（WS） | 8765 | 浏览器访问 | `nanobot webui`（同进程） |

**依赖关系**：
- nanobot WebUI → nanobot gateway → sglang（必） + carbon-api（推荐用）
- 三个 skill → carbon-api（部分功能）+ 业务模块（直调 Python）
- carbon-api → 业务模块（Python import）

---

## 5. 用户消息端到端调用链（一条完整路径）

用户在 WebUI 输入 **"浦东机场附近电量 40%，哪里充电便宜又低碳"**，发生：

```
1. 浏览器 → WS :8765 → nanobot gateway
2. nanobot agent 触发 → 检查 skill 匹配
   → 命中 ev-charging-recommend skill（SKILL.md 关键词匹配）
3. skill 执行 nanobot_ev_recommend.py：
   a. 调 ev_charging.stations.charging_stations.nearest_stations
      → 高德 API / OpenChargeMap（OCM） POI 查询
   b. 调 ev_charging.stations.station_routing.get_route
      → 高德路径规划
   c.（可选）调 ev_charging.recsys.optimizer.ChargingOptimizer
      → Pareto + 六维精排（被 verify_pareto_validity 覆盖）
4. 与此同时，nanobot agent 也走对话路径：
   a. ev_charging.recsys.agents.orchestrator.Orchestrator.chat()
   b. IntentParser.parse() → LLMClient.chat() → sglang /v1/chat/completions
      → sglang 用 Qwen3.5-9B 解析意图为 JSON（被 test_orchestrator_toolcall 覆盖）
   c. tools/registry.dispatch("rank_stations", params)
      → ChargingOptimizer.rank() + UnifiedScorer.score()
   d. Narrator.narrate() → LLMClient → sglang 生成叙述
      → GroundingValidator.validate() 检查幻觉数字
5. nanobot 把叙述 + ev-stations 代码块（充电站列表）回给浏览器
6. WebUI 渲染：
   • Leaflet 地图（StationMap.tsx）标注起终点 + 推荐站 + 周边绿点
   • 充电站卡片（StationCards.tsx）含绿电引导 chip
7. 用户点击"开始导航" → 选站后行程结束 → WebUI 自动调
   POST /api/trip/complete
8. carbon-api trip_complete 端点（api/trip_api.py）：
   a. _account_session() → realtime_engine.account_from_telemetry / _simulate_session
   b. grade_credit_ci_based() + assess_additionality()
   c. generate_unique_credit_id() + register_credit()
      → SQLite 防双计索引 + JSONL 审计快照
   d. anchor_credit_records() → Merkle 块账本（local）或 Fabric Gateway
   e. carbon_to_points() + CreditContract.issue()
   → 用户看到积分入账 + 碳信用等级（A/B/C）
```

每一步都对应已 benchmark 的模块（参见 `docs/task3_subtask12_benchmark_report.md`）。

---

## 6. 一键启动（Mac 形态 B，最常用开发路径）

```bash
# 终端 1：LLM + 碳 API
bash deploy/start_mock_stack.sh
bash deploy/setup_carbon_api.sh && bash deploy/start_carbon_api.sh

# 终端 2：nanobot
bash deploy/setup_nanobot.sh
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background

# 浏览器
open 'http://127.0.0.1:8765/#/?bootstrapSecret=ai4s-local-dev'
```

---

## 7. 故障排查

| 症状 | 检查 | 修复 |
|---|---|---|
| `nanobot webui` 启动后浏览器空白 | `curl http://127.0.0.1:18790/health` | sglang 未起 → 先 `bash deploy/start_sglang.sh` 或 `start_mock_stack.sh` |
| 对话回复 "skill not found" | `~/.nanobot-venv/bin/nanobot status` 看 skills 列表 | `bash scripts/install_nanobot_workspace.sh` 重装 3 个 skill |
| sglang `/v1/chat` 返回 500 | `tail -50 /tmp/sglang_server.log` | 显存不足 → 减小 `--mem-fraction-static`（默认 0.85） |
| 碳积分看板显示 "API 离线" | `curl http://127.0.0.1:8080/healthz` | `LCA_SIGNING_KEY` 未设 → `bash deploy/setup_carbon_api.sh` 生成 |
| `trip/complete` 返回 503 / "重复提交" | `cat carbon_trust/trust/credit_registry/<date>.jsonl` | 同一 episode 已核算过，需换 user/station/started_at 组合 |
| `/api/stt` 503（语音识别不可用） | `pip show faster-whisper` | `.venv/bin/pip install faster-whisper`，模型首次访问需联网 |
| WebUI 老版本（无碳积分分区） | `ls ~/.nanobot-venv/lib/python*/site-packages/nanobot/web/dist` | `bash deploy/build_nanobot_webui.sh` 重放定制 |

---

## 8. 停止顺序

```bash
# 反向停止（先 WebUI，最后 sglang）
~/.nanobot-venv/bin/nanobot gateway stop --config ~/.nanobot/config.json
# 或：pkill -f 'nanobot webui'

bash deploy/start_carbon_api.sh stop

bash deploy/start_sglang.sh stop
# 或 Mac：bash deploy/start_mock_stack.sh stop
```

systemd 部署用 `systemctl stop carbon-api`。

---

## 9. 关键文件索引

| 类别 | 路径 |
|---|---|
| **本文档（端到端流程总览）** | `STARTUP.md` |
| 部署变量清单 | `deploy/env.example`、`env.local`（gitignored secrets 在 `env.secrets`） |
| Linux 详细部署手册 | `deploy/README.md` |
| 服务启动指南（旧但详细） | 本文档 Part 3 |
| 项目架构 / 代码结构 | `CODE_STRUCTURE.md`、`CLAUDE.md` |
| 模块 benchmark 报告 | `docs/task3_subtask12_benchmark_report.md` |
| 修复方案（S1/P1/P2/S2/F1/F2/F3） | `docs/task3_subtask12_remediation_plan.md` |
| 产品方案 | `docs/task3_subtask12_product_report.md` |
| 启动脚本 | `deploy/setup_*.sh`、`deploy/start_*.sh` |
| 服务入口 | `scripts/carbon_api_server.py`、`scripts/mock_sglang_server.py` |
| 业务模块 | `carbon_trust/`（子任务一）+ `ev_charging/recsys/`（子任务二） |
| nanobot skill 源 | `ev_charging/skills/nanobot_{ev_recommend,carbon_points,carbon_verify}.py` |
| WebUI 定制源 | `deploy/webui_overlay/`、`deploy/webui_patches/` |
| 测试套件 | `tests/`（含 `test_orchestrator_toolcall.py`）+ `benchmark/verify_*.py` |

---

## 10. 一图回顾（最小启动序列）

```
[sglang / mock_sglang] :30000    ← 必先起，所有 LLM 调用走这里
        ↑
        │
[carbon-api] :8080               ← 业务后端，可选但推荐（前端定制依赖）
        ↑
        │
[nanobot webui] :8765 + :18790   ← 最后起，作为用户入口
        ↑
        │
   用户浏览器                     ← 输入对话，触发 skill + LLM 链路
```

**最小可用启动**：sglang + nanobot（无 carbon-api，碳积分分区会显示离线，但聊天/推荐可用）。
**完整启动**：sglang + carbon-api + nanobot WebUI 定制 → 端到端 EV 充电闭环。

---

# Part 2 — sglang 调用速查（GPU / Mac-Metal / 纯 CPU / 远程）

---

## 0. 一图决策树

```
你有什么硬件？                用什么推理后端？           项目脚本 / 入口
─────────────────────────────────────────────────────────────────────
Linux + NVIDIA GPU      ──→  sglang + CUDA        ──→  deploy/setup_sglang.sh
(CUDA ≥ 11.8,             (Qwen3.5-9B,             deploy/start_sglang.sh
 RTX 4090D / A100 等)      真实 GPU 推理)          端口 :30000

Mac Apple Silicon       ──→  mlx_lm + Metal       ──→  deploy/start_mock_stack.sh
(M1/M2/M3/M4)             (Qwen3.5-0.8B-8bit,      （mlx_lm :30001 + mock_sglang
                          M 芯片 GPU)               :30000，模拟 sglang 接口）

纯 CPU 服务器           ──→  sglang + CPU 后端    ──→  本项目无现成脚本
(无 GPU / CI / 兼容性       (小模型 Llama-3.2-1B     需手动启 sglang（见第 3 节）
 测试)                     / Qwen2.5-0.5B）        端口 :30000

远程 GPU 服务器         ──→  SSH 隧道指向远程      ──→  本机只跑 nanobot + carbon-api
（自建或云 GPU）            sglang 服务              export SGLANG_BASE_URL=...
                                                    （远程跑 setup_sglang +
                                                    start_sglang 即可）
```

---

## 1. GPU 路径：Linux + CUDA + sglang + Qwen3.5-9B

> 这是**生产 / 演示形态**，对应 `STARTUP.md` 的形态 A。9B 模型在 RTX 4090D 上推理 ~30-50 tokens/s，端到端对话 1-3 秒。

### 1.1 一次性安装

```bash
# Linux 服务器（Ubuntu 20.04+，NVIDIA 驱动 + CUDA 11.8+）
nvidia-smi                              # 验证 CUDA 可用
bash deploy/setup_sglang.sh             # clone sglang + pip install + modelscope 下载 9B
# 可覆盖：SGLANG_REPO / SGLANG_DIR / MODEL_ID / MODEL_CACHE
# 仅补下模型：bash deploy/setup_sglang.sh --model-only
```

后台动作（脚本内）：
1. `git clone https://github.com/sgl-project/sglang.git ~/sglang`
2. `python3 -m pip install -e ~/sglang/python[all]`（editable）
3. `modelscope download Qwen/Qwen3.5-9B → ~/.cache/modelscope/models/`

### 1.2 启动服务

```bash
bash deploy/start_sglang.sh             # 默认 host=0.0.0.0 port=30000 mem-fraction=0.85
bash deploy/start_sglang.sh status      # /health + /v1/models 健康检查
bash deploy/start_sglang.sh stop        # kill 主 PID
```

可覆盖（环境变量）：
- `MODEL_PATH`（默认 `~/.cache/modelscope/models/Qwen/Qwen3.5-9B`）
- `SGLANG_HOST` / `SGLANG_PORT`（默认 `0.0.0.0` / `30000`）
- `SGLANG_MEM_FRACTION`（默认 `0.85`，显存紧张时降到 `0.7`）
- `SGLANG_LOG` / `SGLANG_PID`（默认 `/tmp/sglang_server.{log,pid}`）
- `PYTHON_BIN`（默认 `python3`，须是装了 sglang 的环境）

### 1.3 等价手动命令（脚本内部即此调用）

```bash
python3 -m sglang.launch_server \
  --model-path ~/.cache/modelscope/models/Qwen/Qwen3.5-9B \
  --host 0.0.0.0 \
  --port 30000 \
  --mem-fraction-static 0.85 \
  --reasoning-parser qwen3 \
  --tool-call-parser qwen3_coder
```

关键 sglang 参数解释：
| 参数 | 含义 | 何时改 |
|---|---|---|
| `--model-path` | 模型权重路径或 HuggingFace ID | 换模型（如 14B / 32B） |
| `--host 0.0.0.0` | 监听全部网卡（远程可访问） | 仅本机用改 `127.0.0.1` |
| `--port 30000` | OpenAI 兼容 API 端口 | 与其他服务冲突时改 |
| `--mem-fraction-static 0.85` | 预占 GPU 显存比例 | OOM 时降到 0.7；多卡共享时降到 0.4 |
| `--reasoning-parser qwen3` | Qwen3 thinking 模式解析器 | Qwen2.5 系列去掉 |
| `--tool-call-parser qwen3_coder` | Qwen3 工具调用解析器 | 不用 tool calling 可去掉 |
| `--tp 2`（可选） | 张量并行（多 GPU） | 2 张 GPU 加速 14B+ 模型 |
| `--device cuda:1`（可选） | 指定第 N 块 GPU | 多 GPU 机器指定单卡 |

### 1.4 调用方（业务侧）

```python
# ev_charging/recsys/serving/llm_client.py:113
client = LLMClient(base_url="http://localhost:30000")
# 等价：export SGLANG_BASE_URL=http://localhost:30000
# 等价：recsys.yaml 中 sglang_base_url: http://localhost:30000
```

```bash
# 端到端测试
curl http://localhost:30000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "Qwen/Qwen3.5-9B",
    "messages": [{"role": "user", "content": "上海谷电时段是几点"}],
    "chat_template_kwargs": {"enable_thinking": false}
  }'
```

### 1.5 GPU 监控

```bash
# 推理时实时看显存
watch -n 1 nvidia-smi

# sglang 内部 metrics（v0.4+）
curl http://localhost:30000/metrics | grep -E "sglang|tokens"
```

---

## 2. Mac-Metal 路径：mlx_lm + mock_sglang（macOS Apple Silicon）

> 这是**开发形态**，对应 STARTUP.md 形态 B。Mac 无 CUDA，但 M 芯片有 Metal GPU；mlx_lm 是 Apple 官方 MLX 框架的 OpenAI 兼容 server。`mock_sglang_server.py` 把 mlx_lm 包装成 sglang 接口形态，让上层 LLMClient 无感切换。

### 2.1 一次性准备

```bash
# 项目 .venv 已含 mlx_lm（在 requirements 中），如未装：
.venv/bin/pip install mlx_lm

# 首次启动会经 hf-mirror.com 下载模型（约 1 GB）
# 默认模型：mlx-community/Qwen3.5-0.8B-8bit
# 可换更大的：export MLX_MODEL=mlx-community/Qwen2.5-7B-Instruct-4bit（约 4.3 GB）
```

### 2.2 一键启动（同时起 mlx_lm + mock_sglang）

```bash
bash deploy/start_mock_stack.sh           # 启动两个服务并健康检查
bash deploy/start_mock_stack.sh status    # 健康检查
bash deploy/start_mock_stack.sh stop      # 停止
```

可覆盖（环境变量）：
- `MLX_MODEL`（默认 `mlx-community/Qwen3.5-0.8B-8bit`）
- `MLX_PORT`（默认 `30001`，mlx_lm 监听）
- `MOCK_PORT`（默认 `30000`，mock_sglang 监听，与真实 sglang 一致）
- `MOCK_LLM_TIMEOUT_S`（默认 `60`，润色任务最长等 LLM 秒数）
- `EV_STATION_SOURCE`（默认 `demo`，设 `live` + `AMAP_API_KEY` 接真实高德站点）
- `HF_ENDPOINT`（默认 `https://hf-mirror.com`，国内镜像）

### 2.3 等价手动命令（脚本内部即此调用）

**mlx_lm server**（Mac Apple Silicon Metal GPU）：
```bash
HF_ENDPOINT=https://hf-mirror.com HF_HUB_DISABLE_XET=1 \
  python -m mlx_lm server \
  --model mlx-community/Qwen3.5-0.8B-8bit \
  --host 127.0.0.1 \
  --port 30001 \
  --chat-template-args '{"enable_thinking": false}'
```

**mock_sglang_server.py**（包装层，给 nanobot 提供 sglang 形态接口）：
```bash
MOCK_LLM_BASE_URL=http://127.0.0.1:30001/v1 \
MOCK_LLM_MODEL=mlx-community/Qwen3.5-0.8B-8bit \
MOCK_LLM_TIMEOUT_S=60 \
  python scripts/mock_sglang_server.py
# 默认监听 :30000，自动把 OpenAI /v1/chat/completions 透传到 mlx_lm
```

### 2.4 调用方（业务侧）

业务代码 0 改动 —— `LLMClient` 仍连 :30000，环境变量自动生效：
```bash
export SGLANG_BASE_URL=http://127.0.0.1:30000
# 或在 env.local 里设：
#   export SGLANG_BASE_URL="${SGLANG_BASE_URL:-http://127.0.0.1:30000}"
```

### 2.5 注意事项

- **0.8B-8bit 模型**只够做"润色/简单对话"，复杂意图解析可能跑飞；演示建议升到 `mlx-community/Qwen2.5-7B-Instruct-4bit`（约 4.3GB，M1 Pro+ 流畅）
- **首次下载**通过 `hf-mirror.com`（国内加速），约 1-5 分钟
- **沙箱限制**：MLX 需要访问 Metal GPU，**不能在 Claude Code 等沙箱 shell 中跑**，必须正常 macOS 终端
- **不用 sglang**：本路径完全不装 sglang，省去 Linux-only 依赖

---

## 3. 纯 CPU 路径：sglang + CPU 后端（无 GPU 服务器 / CI）

> 项目**无现成脚本**，但 sglang 官方 v0.4+ 支持 CPU 后端（基于 Intel AMX / AVX-512）。性能远低于 GPU，但可跑小模型用于 CI / 兼容性测试 / 离线开发。

### 3.1 适用场景

- Linux CI runner 无 GPU
- 本地无 GPU 的开发机（Intel Mac / 老 Linux 笔记本）
- sglang 行为兼容性测试（不想引入 mlx_lm 依赖）

### 3.2 安装

```bash
# sglang CPU 后端需要从源码编译（pip 包默认走 CUDA）
git clone https://github.com/sgl-project/sglang.git ~/sglang
cd ~/sglang

# Linux x86_64（Intel CPU 推荐，AMX 加速）
pip install -e "python[cpu]" --no-build-isolation

# 验证 CPU 后端可用
python -c "import sglang; print(sglang.__version__)"
SGLANG_USE_CPU=1 python -m sglang.check_env
```

### 3.3 启动（手动）

```bash
# 选小模型：Qwen2.5-0.5B / Llama-3.2-1B 这一级别（CPU 跑 7B+ 不现实）
SGLANG_USE_CPU=1 \
python -m sglang.launch_server \
  --model Qwen/Qwen2.5-0.5B-Instruct \
  --host 127.0.0.1 \
  --port 30000 \
  --device cpu \
  --reasoning-parser qwen3 \
  --tool-call-parser qwen3_coder \
  2>&1 | tee /tmp/sglang_cpu.log
```

关键差异（vs GPU）：
- `--device cpu`：强制 CPU 推理
- `SGLANG_USE_CPU=1`：环境变量启用 CPU kernel
- 不传 `--mem-fraction-static`（CPU 走内存，无显存预占概念）
- 模型限制 ≤ 3B 参数（再大首 token 延迟 > 10s，无实用价值）

### 3.4 性能参考

| 模型 | GPU（4090D） | Mac M2 Pro Metal | Intel Xeon CPU |
|---|---|---|---|
| Qwen2.5-0.5B | ~80 tok/s | ~50 tok/s | ~15 tok/s |
| Qwen2.5-1.5B | ~70 tok/s | ~30 tok/s | ~5 tok/s |
| Qwen3.5-9B | ~40 tok/s | ❌ 显存不足 | ❌ 完全不可用 |

> 纯 CPU 仅推荐用于：CI 跑通链路 / 离线单测 / 兼容性验证。**真实对话体验远差于 GPU 和 Metal**。

### 3.5 项目集成建议

如果要把 CPU 路径纳入项目，建议加一个 `deploy/start_sglang_cpu.sh`：

```bash
#!/usr/bin/env bash
# 占位（未实现）：sglang CPU 后端启动
# 1. 安装：pip install -e "sglang/python[cpu]"
# 2. 启动：见第 3.3 节手动命令
# 3. 设 SGLANG_BASE_URL=http://127.0.0.1:30000
```

当前推荐做法：CI 用 `tests/test_orchestrator_toolcall.py` 的 `MockLLMClient`（0.08s 跑 13 测试，零 LLM 依赖），无需真起 CPU sglang。

---

## 4. 远程 sglang + 本地 nanobot

> 本机无 GPU，但有云 GPU / 自建 GPU 服务器。本地只跑 nanobot + carbon-api，sglang 经 SSH 隧道或公网访问。

### 4.1 远程服务器（一次性）

```bash
# 在远程 GPU 服务器（如云 GPU / 自建 Linux）上：
cd /root/AI4S
bash deploy/setup_sglang.sh
bash deploy/start_sglang.sh           # 监听 0.0.0.0:30000
```

如需限制只允许 SSH 隧道访问，改 start_sglang.sh 的 `SGLANG_HOST=127.0.0.1`。

### 4.2 本机连接

**方式 A：SSH 隧道（推荐，安全）**
```bash
ssh -L 30000:127.0.0.1:30000 user@gpu-server.example.com -N
# 本机 curl http://127.0.0.1:30000/health → 走隧道到远程 sglang
```

**方式 B：公网直连（生产建议加 IP 白名单 + 反代）**
```bash
export SGLANG_BASE_URL=http://gpu-server.example.com:30000
```

**方式 C：env.local 配置（持久化）**
```bash
# 在本机 env.local 里设
export SGLANG_BASE_URL="${SGLANG_BASE_URL:-http://127.0.0.1:30000}"
# 隧道场景保持默认 127.0.0.1：30000，SSH 隧道会自动转发
```

### 4.3 验证

```bash
. env.local
curl ${SGLANG_BASE_URL}/health
curl ${SGLANG_BASE_URL}/v1/models | jq '.data[0].id'   # 期望返回 Qwen3.5-9B
```

之后 nanobot / carbon-api / orchestrator 都会自动用远程 sglang。

---

## 5. 四路径对比速查表

| 维度 | GPU（CUDA） | Mac-Metal（mlx_lm） | 纯 CPU（sglang CPU 后端） | 远程 sglang |
|---|---|---|---|---|
| **硬件** | Linux + NVIDIA GPU | Mac Apple Silicon | Linux/Intel CPU | 任意（本机 + 远程 GPU） |
| **后端** | sglang + CUDA | mlx_lm + Metal | sglang + CPU kernel | sglang + CUDA（远程） |
| **项目脚本** | `deploy/setup_sglang.sh` + `start_sglang.sh` | `deploy/start_mock_stack.sh` | 无现成脚本 | 远程同 GPU 路径 + 本地 env 配置 |
| **典型模型** | Qwen3.5-9B | Qwen3.5-0.8B-8bit / Qwen2.5-7B-4bit | Qwen2.5-0.5B / Llama-3.2-1B | Qwen3.5-9B（远程） |
| **推理速度** | ~40 tok/s（9B） | ~30 tok/s（7B-4bit）/ ~80（0.8B） | ~15 tok/s（0.5B） | ~40 tok/s（远程，受网络抖动） |
| **首次安装** | 30-60 分钟（含模型下载 9B ~17GB） | 5-15 分钟（含 1-4GB 模型） | 10-20 分钟（含编译） | 本机 0 分钟 |
| **使用场景** | 生产 / 演示 / 性能基准 | 本地开发 / 演示 / 调试 | CI / 兼容性测试 / 离线无网络 | 本机无 GPU 但有云算力 |
| **业务代码改动** | 0 | 0 | 0 | 0 |
| **建议人群** | 评审 / 客户演示 | Mac 开发同事 | CI runner | 远程办公 |

---

## 6. 各路径下 LLMClient 是怎么知道连哪个的

`ev_charging/recsys/serving/llm_client.py:148-152` 优先级链：

```
显式 base_url 参数
    ↓（无）
SGLANG_BASE_URL 环境变量
    ↓（无）
recsys.yaml 里 sglang_base_url 字段
    ↓（无）
http://localhost:30000（兜底默认）
```

**实操约定**：

- 本机 Mac 跑 `start_mock_stack.sh` → 自动 source 后 `SGLANG_BASE_URL=http://127.0.0.1:30000`，指向 mock_sglang
- 本机 Linux 跑 `start_sglang.sh` → 默认 `http://localhost:30000`，直连真实 sglang
- 远程 → 本机 `env.local` 设 `SGLANG_BASE_URL=http://gpu-server.example.com:30000` 或 SSH 隧道
- 单测 / CI → 不连任何 sglang，用 `MockLLMClient`（见 `tests/test_orchestrator_toolcall.py`）

---

## 7. 排错速查

| 症状 | 路径 | 检查 | 修复 |
|---|---|---|---|
| `start_sglang.sh` 启动后 `/health` 超时 | GPU | `tail -50 /tmp/sglang_server.log` | OOM → 降 `SGLANG_MEM_FRACTION=0.7`；CUDA 版本不匹配 → 重装 |
| `nvidia-smi` 找不到 GPU | GPU | 驱动是否装好 | 装 NVIDIA driver + CUDA toolkit |
| `start_mock_stack.sh` 卡在"下载约 1GB 权重" | Mac | 网络 / hf-mirror 可达性 | `curl -I https://hf-mirror.com`；或预下载放 `~/.cache/huggingface/` |
| mlx_lm 报"无法访问 Metal" | Mac | 是否在沙箱 shell | 改正常 macOS 终端（不要在 Claude Code 沙箱里跑） |
| mock_sglang 调用 mlx_lm 超时 | Mac | `tail /tmp/mlx_llm.log` | 换更小模型 `MLX_MODEL=mlx-community/Qwen3.5-0.8B-8bit` |
| nanobot 报 "connection refused :30000" | 全部 | sglang/mlx 是否在跑 | `curl http://127.0.0.1:30000/health` 验证；先起推理服务再起 nanobot |
| CPU 模式跑得超慢 | CPU | 模型是否 ≤ 3B | 换 `Qwen/Qwen2.5-0.5B-Instruct`；CPU 跑 7B+ 不实用 |
| 远程 sglang 偶发 504 | 远程 | 网络抖动 | 加重试 `LLMClient(max_retries=5)`；或本地配 mock_sglang 兜底 |

---

## 8. 关键代码索引

| 类别 | 路径 |
|---|---|
| LLM 客户端（OpenAI 兼容，含重试/超时/health） | `ev_charging/recsys/serving/llm_client.py:113` |
| LLM 配置（base_url 优先级） | 同上 `LLMClient.__init__` L124-L162 |
| GPU 路径安装脚本 | `deploy/setup_sglang.sh` |
| GPU 路径启动脚本 | `deploy/start_sglang.sh` |
| Mac 路径启动脚本（mlx + mock） | `deploy/start_mock_stack.sh` |
| Mac mock 服务（包装 mlx_lm 为 sglang 形态） | `scripts/mock_sglang_server.py` |
| Orchestrator 三个 LLM 调用点 | `ev_charging/recsys/agents/{orchestrator,intent_parser,narrator,proactive}.py` |
| 单测（不需任何 sglang） | `tests/test_orchestrator_toolcall.py`（13 测试，0.08s） |
| 端到端启动顺序 | `STARTUP.md` 第 2-3 章 |

---

# Part 3 — 服务详细手册（nanobot 配置 + LCA 脚本 + skill 手动测试）

---

## nanobot 网关配置（Linux GPU 生产形态）

### 配置文件：`~/.nanobot/config.json`

由 `deploy/setup_nanobot.sh` 从 `deploy/nanobot_config.template.json` 生成，关键字段：

| 路径 | 值 | 说明 |
|---|---|---|
| `agents.defaults.model` | `/root/.cache/modelscope/models/Qwen/Qwen3.5-9B` | 模型路径 |
| `agents.defaults.provider` | `custom` | 自定义 OpenAI 兼容后端 |
| `providers.custom.apiBase` | `http://localhost:30000/v1` | 指向 sglang |
| `providers.custom.extraBody` | `{"chat_template_kwargs": {"enable_thinking": false}}` | 关 Qwen3 thinking 模式（静态配置，比 `thinkingStyle` 更可靠） |

### Skills 加载机制

- 目录：`~/.nanobot/workspace/skills/`（workspace 优先于 builtin `nanobot/skills/`）
- 每个 skill = `<name>/SKILL.md` + `scripts/run.sh`
- 由 `SkillsLoader` 发现，摘要嵌入 system prompt，agent 按需 `read_file` 完整 SKILL.md

### 验证配置

```bash
/root/.nanobot-venv/bin/nanobot status                    # 检查配置 + skill 加载
/root/.nanobot-venv/bin/nanobot agent -m "<message>" --logs  # 单次对话 + 显示工具调用
```

`--logs` 关键：能看到 agent 真的触发了哪个 skill，便于调试「skill not found」类问题。

### 网关模式（长驻）

```bash
nohup /root/.nanobot-venv/bin/nanobot gateway --port 18790 \
  > /tmp/nanobot.log 2>&1 &

# 健康检查
curl http://127.0.0.1:18790/health
tail -f /tmp/nanobot.log

# 停止
kill $(ps aux | grep "nanobot gateway" | grep -v grep | awk '{print $2}')
```

或更简便：`nanobot webui --no-open --yes --background`（同进程起 gateway + WebUI，详见 `STARTUP.md`）。

---

## LCA 分析脚本（手动按需运行）

```bash
# V4 批处理（6 月 / 12 月电力数据，交互式提示输入日期）
python3 scripts/lca_6.py
python3 scripts/lca_12.py

# V5.0 Python API（推荐，5 分钟分辨率）
PYTHONPATH=/workspace/AI4S python3 -c "
from infrastructure.api.v5_core import run_lca_accounting_v5
result = run_lca_accounting_v5(
    accounting_date='2024-12-24',
    power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
    region='cn-east-shanghai',
    mode='batch',
)
print(result['summary'])
"

# 独立验证核算结果（无需主系统）
python3 -m carbon_trust.trust.verify \
  --receipt carbon_trust/trust/artifacts/<date>_receipt.json
```

---

## nanobot Skill 手动测试

通过 nanobot skill 包装脚本（走完整 SKILL.md 路径，推荐）：

```bash
# 路线续航 + 充电站推荐
~/.nanobot/workspace/skills/ev-charging-recommend/scripts/run.sh \
  --mode recommend --soc 40 --target-soc 90 \
  --from-loc "浦东机场" --dest "虹桥机场" --hours 2

# 仅查碳强度
~/.nanobot/workspace/skills/ev-charging-recommend/scripts/run.sh --mode carbon_only

# LCA 碳核算（重算并验证）
~/.nanobot/workspace/skills/carbon-trust-verify/scripts/run.sh --action lca --date 2024-12-24

# 碳积分余额查询
~/.nanobot/workspace/skills/carbon-points/scripts/run.sh --action balance --user demo
```

或直接调用底层 Python（等价，跳过 nanobot 包装，便于 debug）：

```bash
PYTHONPATH=/workspace/AI4S python3 ev_charging/skills/nanobot_ev_recommend.py --mode carbon_only
```

---

## 端口一览

| 服务 | 地址 | 用途 |
|------|------|------|
| sglang（真实 GPU） | `0.0.0.0:30000` | OpenAI 兼容 LLM API（Qwen/Qwen3.5-9B） |
| mock sglang（Mac） | `localhost:30000` | 同口 OpenAI 兼容 mock（规则化 + 透传 mlx_lm） |
| nanobot gateway HTTP | `127.0.0.1:18790` | REST + 健康检查 |
| nanobot WebSocket + WebUI | `127.0.0.1:8765` | 聊天连接 + React 工作台（`nanobot webui` 同进程） |
| 碳积分 API | `0.0.0.0:8080` | `/api/carbon/*` + `/api/trip/complete` + `/api/tts` + `/api/stt` |

完整端口依赖图见 [`STARTUP.md`](STARTUP.md) 第 4 章。

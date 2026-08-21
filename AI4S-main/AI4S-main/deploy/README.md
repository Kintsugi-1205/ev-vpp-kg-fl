# Linux GPU 服务器从零部署（sglang → nanobot → workspace → 官方 WebUI）

面向全新 Linux GPU 服务器（Ubuntu + NVIDIA 驱动 + CUDA，如 RTX 4090D）的完整部署
步骤。所有脚本均幂等，可重复执行；端口/参数与 `STARTUP.md` Part 3 记录的既有环境一致
（sglang 30000、nanobot gateway 18790/8765，官方 WebUI 与 WS 同口 8765）。

Mac 本机开发（无 CUDA）不走本文，见 `STARTUP.md` Part 3 第 0 节
（mock sglang + `SGLANG_BASE_URL` 远程降级）。

## 前置

- Ubuntu 20.04+，`python3 >= 3.10`，NVIDIA 驱动 + CUDA 可用（`nvidia-smi` 正常）
- 仓库已克隆到服务器（下文假设 `/root/AI4S`，可通过 `AI4S_ROOT` 覆盖）
- 磁盘余量 ≥ 30 GB（Qwen3.5-9B 权重 + pip 缓存）

## 1. sglang 安装与模型下载

```bash
cd /root/AI4S
bash deploy/setup_sglang.sh          # clone sglang → pip install → modelscope 下载 Qwen3.5-9B
# 仅补下模型：bash deploy/setup_sglang.sh --model-only
```

可覆盖的环境变量：`SGLANG_REPO`、`SGLANG_DIR`（默认 `~/sglang`）、
`MODEL_ID`（默认 `Qwen/Qwen3.5-9B`）、`MODEL_CACHE`（默认 `~/.cache/modelscope/models`）。

## 2. 启动 sglang 推理服务器

```bash
bash deploy/start_sglang.sh          # 启动（port 30000, mem-fraction-static 0.85,
                                     #  qwen3 reasoning/tool-call parser）+ 健康检查
bash deploy/start_sglang.sh status   # curl /health + /v1/models
bash deploy/start_sglang.sh stop     # 停止（kill 主 PID，scheduler/detokenizer 一并退出）
```

日志 `/tmp/sglang_server.log`，pid 文件 `/tmp/sglang_server.pid`。
可覆盖：`MODEL_PATH`、`SGLANG_PORT`、`SGLANG_MEM_FRACTION` 等（见脚本头部）。

### 2.1 本地开发替代（macOS Apple Silicon）

真实 sglang 需要 CUDA，Mac 上改用本地 mock 推理栈：MLX 本地 LLM
（`mlx_lm.server`，:30001，模型 Qwen2.5-7B-Instruct-4bit）+ mock sglang
（:30000，规则/推荐引擎优先，闲聊透传与文案润色走本地 LLM）：

```bash
bash deploy/start_mock_stack.sh          # 启动（首次自动经 hf-mirror 下载约 4.3GB 权重）
bash deploy/start_mock_stack.sh status   # 健康检查
bash deploy/start_mock_stack.sh stop     # 停止
```

需先 `.venv/bin/pip install mlx-lm`；MLX 依赖 Metal GPU，须在正常 shell 中运行。
也可用 `MOCK_LLM_BASE_URL/MOCK_LLM_API_KEY/MOCK_LLM_MODEL` 指向任何
OpenAI 兼容云端服务替代本地 MLX。

## 3. nanobot 安装与配置

```bash
bash deploy/setup_nanobot.sh
```

该脚本会：

1. 创建独立虚拟环境 `~/.nanobot-venv`（与 sglang 依赖隔离，不要混用）；
2. pip 安装 `nanobot-ai`（HKUDS/nanobot）；
3. 由 `deploy/nanobot_config.template.json` 生成 `~/.nanobot/config.json` ——
   `provider=custom`、`apiBase=${SGLANG_BASE_URL}/v1`、
   `extraBody={"chat_template_kwargs":{"enable_thinking":false}}`（`STARTUP.md` Part 3 已验证配置）；
4. 自动调用 `scripts/install_nanobot_workspace.sh` 装载 workspace（见下节）。

## 4. nanobot workspace（3 个 AI4S 技能）

```bash
AI4S_ROOT=/root/AI4S \
AI4S_PYTHON=/root/autodl-tmp/envs/sglang13/bin/python \
  bash scripts/install_nanobot_workspace.sh
```

将仓库内 `deploy/nanobot_workspace/`（`ev-charging-recommend`、`carbon-trust-verify`、
`carbon-points` 三个 SKILL.md + SOUL/USER/AGENTS/HEARTBEAT/memory）同步到
`~/.nanobot/workspace/`，并替换 SKILL.md 中的 `${AI4S_ROOT}` / `${AI4S_PYTHON}`
占位符。Linux 上不带环境变量执行时即取上述默认值。

验证链路（skill 触发 + sglang 往返）：

```bash
~/.nanobot-venv/bin/nanobot status
~/.nanobot-venv/bin/nanobot agent -m "从浦东机场到虹桥机场，电量40%，哪里充电" --logs
```

启动网关 + 官方 WebUI（React 工作台，含聊天/Skills/会话管理）：

```bash
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background
curl http://127.0.0.1:18790/health
```

## 5. 前端：nanobot 官方 WebUI

浏览器打开 `http://<服务器IP>:8765/#/?bootstrapSecret=<token>`（token 见
`setup_nanobot.sh` 的 `NANOBOT_WS_TOKEN`，默认 `ai4s-local-dev`）：

- **聊天**：直连 gateway WS，agent 自动调用三个自研技能
（ev-charging-recommend / carbon-points / carbon-verify）；
- **Skills 面板**：查看/管理已装载技能；
- **会话管理**：多 topic、历史记录、记忆。

不经 nanobot 的纯 REST 调用：直接挂载 `ev_charging/recsys/api/` 下的 router
（recommend/chat/profile_api/voice）到任意 FastAPI 应用即可。

环境变量：`SGLANG_BASE_URL`（默认 `http://localhost:30000`）、
`AMAP_API_KEY`（可选，写入 `env.local`）。

## 6. 一键回顾

```bash
bash deploy/setup_sglang.sh && bash deploy/start_sglang.sh   # LLM
bash deploy/setup_nanobot.sh                                  # nanobot + workspace
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background # 网关 + 官方 WebUI
```

| 服务 | 端口 | 健康检查 |
|------|------|----------|
| sglang | 30000 | `curl localhost:30000/health` |
| nanobot gateway | 18790 (HTTP) / 8765 (WS+WebUI) | `curl 127.0.0.1:18790/health` |
| 碳积分 + TTS API | 8080 | `curl 127.0.0.1:8080/healthz` |

## 6A. 碳积分 API 服务（scripts/carbon_api_server.py）

### 6A.1 首次部署（Linux / macOS 通用）

```bash
bash deploy/setup_carbon_api.sh
# → 创建 .venv（若缺）
# → .venv/bin/pip install -r requirements.txt（含 certifi / cryptography 等新增依赖）
# → 生成 env.secrets（LCA_SIGNING_KEY 64 hex 字符；chmod 600；已 gitignore）
# → 首次拷贝 deploy/env.example → env.local（默认值，可入库）
```

切到 PKI 后端（第三方可公开验签的抗抵赖签名）：

```bash
LCA_SIG_BACKEND=pki bash deploy/setup_carbon_api.sh
# → 生成 ECDSA-P256 密钥对（lca_signing_key.pem / lca_verify_pubkey.pem）
# → PEM inline 化后写入 env.secrets 的 LCA_SIGNING_KEY_PEM / LCA_VERIFY_PUBKEY_PEM
# → 私钥建议生产转储到 KMS/HSM 后删除本机副本，公钥可公开发布
```

幂等：env.secrets 已含目标 KEY 时跳过生成；多次运行安全。

### 6A.2 启动 / 停止 / 健康检查

```bash
bash deploy/start_carbon_api.sh           # 启动（后台 nohup，30s 健康检查）
bash deploy/start_carbon_api.sh status    # 仅 curl /healthz
bash deploy/start_carbon_api.sh stop      # 停止（pid 文件优先，缺则 pkill 兜底）
bash deploy/start_carbon_api.sh restart   # stop + start
bash deploy/start_carbon_api.sh foreground  # 前台运行（调试用，日志直接 stdout）
```

启动前自动 `source env.local + env.secrets`；缺 env.local 提示先 setup。
PID 文件 `/tmp/carbon_api_server.pid`、日志 `/tmp/carbon_api_server.log`（可经
`CARBON_API_PID` / `CARBON_API_LOG` 覆盖）。端口占用或环境校验失败立即 exit 1。

### 6A.3 systemd 服务（生产部署）

```bash
# 1) 写一份本机 unit（替换 ${REPO_ROOT} / ${SERVICE_USER} 占位符）
sudo sed -e "s|\${REPO_ROOT}|/opt/AI4S|g" \
         -e "s|\${SERVICE_USER}|carbon|g" \
         -e "s|\${SERVICE_GROUP}|carbon|g" \
         deploy/carbon-api.service > /etc/systemd/system/carbon-api.service

# 2) 创建专用用户与目录归属
sudo useradd --system --shell /usr/sbin/nologin --home /opt/AI4S carbon
sudo chown -R carbon:carbon /opt/AI4S

# 3) 启用并启动
sudo systemctl daemon-reload
sudo systemctl enable --now carbon-api
sudo systemctl status carbon-api
sudo journalctl -u carbon-api -f           # 实时日志
```

unit 内 `ExecStart=/bin/bash -c 'set -a; . env.local; . env.secrets; ... exec python ...'`
保留与 `start_carbon_api.sh` 完全一致的 source 语义，避免双源维护。
`Restart=on-failure` + `RestartSec=3s` 让 uvicorn 异常退出时自动拉起；
`ProtectSystem=strict` + `ReadWritePaths` 限制只能写 credit_registry / workspace，
其他目录只读。

### 6A.4 环境变量速查

| 变量 | 必填 | 默认 | 来源 |
|------|------|------|------|
| `LCA_SIGNING_KEY` | HMAC 后端必填 | — | `openssl rand -hex 32`，放 env.secrets |
| `LCA_SIG_BACKEND` | 否 | hmac | env.local（hmac / pki） |
| `LCA_SIGNING_KEY_PEM` | PKI 后端必填 | — | env.secrets，PEM inline |
| `LCA_VERIFY_PUBKEY_PEM` | PKI 后端必填 | — | env.secrets，公钥 PEM inline |
| `LEDGER_BACKEND` | 否 | local | env.local（local / fabric） |
| `FABRIC_*` | fabric 后端必填 | — | env.secrets（含 cert/key 路径） |
| `TRIP_MODE` | 否 | auto | env.local（auto / demo） |
| `CARBON_API_PORT` | 否 | 8080 | env.local |
| `SGLANG_BASE_URL` | 否 | http://127.0.0.1:30000 | env.local 或 start_mock_stack.sh |

`scripts/carbon_api_server.py` 启动前 inline 校验上述必填项，缺即 `sys.exit(2)` +
提示生成命令——避免运行时第一个签名请求才发现配置缺失。

### 6A.5 一键启动顺序（碳积分 API 闭环）

```bash
# 1) LLM 推理（GPU 服务器或本机 mock 栈）
bash deploy/setup_sglang.sh && bash deploy/start_sglang.sh

# 2) 碳积分 API（本服务）
bash deploy/setup_carbon_api.sh && bash deploy/start_carbon_api.sh

# 3) nanobot 网关 + WebUI（消费碳积分 API）
bash deploy/setup_nanobot.sh
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background

# 4) 验证
curl http://127.0.0.1:8080/healthz                          # 碳 API
curl 'http://127.0.0.1:8080/api/carbon/summary?user=demo'   # 碳积分
curl http://127.0.0.1:30000/health                          # sglang
```

## 7. WebUI 定制构建（EV 前端增强）

在 nanobot 官方 WebUI（v0.3.0，Vite + React + TS）框架内叠加五项 EV 定制：
删除侧边栏 Automations、侧边栏新增碳积分入口（点击打开 Settings 碳积分分区，
不再占用 Settings 内部导航）、聊天内 `ev-stations`
代码块渲染为可点击的充电站卡片（含绿电引导 chip：非应急场景卡片携带
`best_hour/best_points/best_period` 字段时展示「等 HH 点谷电充可得 +N 分」）、
卡片上方 Leaflet 地图标注出发地/目的地/
各推荐站位置及周边其余站绿点（高德瓦片，与站点 GCJ-02 坐标同系免转换）、TTS 朗读 + 本地
whisper 语音输入（录音上传 /api/stt 转写）。
定制源码保存在 AI4S 仓库，可重放、可升级：

- `deploy/webui_overlay/`：**新增**组件源文件（6 个），构建时原样复制进
  `webui/src/`——`components/settings/CarbonSettings.tsx`（碳积分分区）、
  `components/StationCards.tsx`（充电站卡片）、
  `components/StationMap.tsx`（Leaflet 地图标注起终点、推荐站与周边站绿点）、
  `components/MessageSpeakButton.tsx`（朗读按钮）、
  `hooks/useSpeechInput.ts`（录音 → /api/stt 语音转写）、`lib/ev-bridge.ts`（发送桥 + TTS）；
- `deploy/webui_patches/apply_source_edits.py`：对官方**既有**文件的 25 处最小
  编辑（幂等，重复执行自动跳过已应用项），是实际生效的 patch 机制；
- `deploy/webui_patches/ev-customizations.patch`：`git diff` 生成的补丁存档，
  供人工 review 全部改动点（不参与构建）。

### 构建与替换

```bash
bash deploy/build_nanobot_webui.sh
```

脚本幂等，依次执行：

1. clone/fetch `https://github.com/HKUDS/nanobot` 至 `~/Code/ai4s/nanobot-src`，
   checkout `v0.3.0` 并将 `webui/src` 还原为净源（保证重复执行不叠加）；
2. 复制 `deploy/webui_overlay/` 下新组件进 `webui/src/`；
3. 运行 `apply_source_edits.py` 应用 23 处编辑；
4. `npm install && npm run build`（产物在 `<src>/nanobot/web/dist`）；
5. 首次执行先把安装包内原始 dist 备份为 `dist.orig`，再替换
   `~/.nanobot-venv/lib/python3.12/site-packages/nanobot/web/dist`。

完成后重启 WebUI 生效：

```bash
pkill -f 'nanobot webui' || true
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background
```

可用环境变量覆盖默认值：`NANOBOT_SRC`（源码目录）、`NANOBOT_TAG`（版本 tag）、
`SITE_DIST`（安装包 dist 路径）。

### 运行依赖

定制前端的碳积分分区、TTS 朗读与语音输入依赖本仓库的碳积分 API（端口 8080）：

```bash
nohup .venv/bin/python scripts/carbon_api_server.py > /tmp/carbon_api.log 2>&1 &
curl http://127.0.0.1:8080/healthz
```

API 不在线时前端自动降级：Settings 显示离线提示，朗读回退浏览器
`speechSynthesis`。语音输入为 MediaRecorder 录音上传 `/api/stt`，由本地
faster-whisper（base 模型，CPU int8）转写，需 `pip install faster-whisper`；
API 离线或未装 whisper 时输入框显示转写失败提示。

### 升级 nanobot 时重放定制

```bash
NANOBOT_TAG=v0.4.0 bash deploy/build_nanobot_webui.sh
```

若新版本源码结构变化导致 `apply_source_edits.py` 某条编辑 FAILED，按报错中的
描述在新源码中定位对应位置，更新该条编辑的 old/new 文本后重跑即可。

### 还原官方前端

```bash
DIST=~/.nanobot-venv/lib/python3.12/site-packages/nanobot/web
rm -rf "$DIST/dist" && cp -R "$DIST/dist.orig" "$DIST/dist"
```

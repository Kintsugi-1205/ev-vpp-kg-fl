#!/usr/bin/env bash
# 安装 nanobot（HKUDS/nanobot）并配置对接 sglang（Mac / Linux 通用）。
#
# 步骤：
#   1. 创建独立虚拟环境 ~/.nanobot-venv（与 `STARTUP.md` Part 3 环境隔离原则一致）
#   2. pip 安装 nanobot-ai（HKUDS/nanobot 的 PyPI 发行名）
#   3. 由 deploy/nanobot_config.template.json 生成 ~/.nanobot/config.json
#   4. 调用 scripts/install_nanobot_workspace.sh 装载 3 个 AI4S 技能
#
# 环境变量：
#   SGLANG_BASE_URL   LLM 服务地址（默认 http://localhost:30000，可指向 mock/远程）
#   NANOBOT_MODEL     模型标识（默认按平台：Mac=mock 模型 ID；Linux=本地模型路径）
#   NANOBOT_VENV      虚拟环境位置（默认 ~/.nanobot-venv）
#   PYTHON_BIN        创建虚拟环境的 Python（nanobot-ai 需要 >=3.11）
#   NANOBOT_WS_TOKEN  gateway WebSocket 静态 token（默认 ai4s-local-dev，前端连接需携带）
#
# 用法：
#   PYTHON_BIN=python3.11 bash deploy/setup_nanobot.sh
#
# 验证（安装完成后）：
#   ~/.nanobot-venv/bin/nanobot status
#   ~/.nanobot-venv/bin/nanobot agent -m "从浦东机场到虹桥机场，电量40%，哪里充电" --logs

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "${SCRIPT_DIR}")"

NANOBOT_VENV="${NANOBOT_VENV:-$HOME/.nanobot-venv}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
NANOBOT_HOME="${NANOBOT_HOME:-$HOME/.nanobot}"
SGLANG_BASE_URL="${SGLANG_BASE_URL:-http://localhost:30000}"
API_BASE="${SGLANG_BASE_URL%/}/v1"
NANOBOT_WS_TOKEN="${NANOBOT_WS_TOKEN:-ai4s-local-dev}"
TEMPLATE="${SCRIPT_DIR}/nanobot_config.template.json"

case "$(uname -s)" in
  Darwin)
    # Mac：默认对接 mock server（scripts/mock_sglang_server.py）或远程隧道
    NANOBOT_MODEL="${NANOBOT_MODEL:-mock/Qwen3.5-9B}"
    ;;
  *)
    # Linux GPU 服务器：本地 modelscope 模型路径（与 `STARTUP.md` Part 3 一致）
    NANOBOT_MODEL="${NANOBOT_MODEL:-$HOME/.cache/modelscope/models/Qwen/Qwen3.5-9B}"
    ;;
esac

echo "[setup_nanobot] 1/4 创建虚拟环境 ${NANOBOT_VENV}"
if [[ ! -x "${NANOBOT_VENV}/bin/python" ]]; then
  "${PYTHON_BIN}" -m venv "${NANOBOT_VENV}"
fi
"${NANOBOT_VENV}/bin/pip" install --upgrade pip --quiet

echo "[setup_nanobot] 2/4 安装 nanobot-ai（HKUDS/nanobot）"
"${NANOBOT_VENV}/bin/pip" install --upgrade nanobot-ai

echo "[setup_nanobot] 3/4 生成 ${NANOBOT_HOME}/config.json"
mkdir -p "${NANOBOT_HOME}"
if [[ -f "${NANOBOT_HOME}/config.json" ]]; then
  cp "${NANOBOT_HOME}/config.json" "${NANOBOT_HOME}/config.json.bak"
  echo "  已备份现有配置 → config.json.bak"
fi
sed -e "s|__MODEL__|${NANOBOT_MODEL}|g" \
    -e "s|__API_BASE__|${API_BASE}|g" \
    -e "s|__WORKSPACE__|${NANOBOT_HOME}/workspace|g" \
    -e "s|__WS_TOKEN__|${NANOBOT_WS_TOKEN}|g" \
    "${TEMPLATE}" > "${NANOBOT_HOME}/config.json"
echo "  provider=custom apiBase=${API_BASE} model=${NANOBOT_MODEL}"

echo "[setup_nanobot] 4/4 装载 AI4S workspace（3 个技能）"
bash "${REPO_ROOT}/scripts/install_nanobot_workspace.sh"

echo ""
echo "[setup_nanobot] 完成。验证："
echo "  ${NANOBOT_VENV}/bin/nanobot status"
echo "  ${NANOBOT_VENV}/bin/nanobot agent -m \"从浦东机场到虹桥机场，电量40%，哪里充电\" --logs"
echo "官方 WebUI（网关 HTTP :18790 / WS+前端 :8765）："
echo "  ${NANOBOT_VENV}/bin/nanobot webui --no-open --yes --background"
echo "浏览器打开（bootstrapSecret 即 WS token）："
echo "  http://127.0.0.1:8765/#/?bootstrapSecret=${NANOBOT_WS_TOKEN}"

#!/usr/bin/env bash
# 启动本地 mock 推理栈（macOS Apple Silicon）：
#   MLX 本地 LLM（mlx_lm.server，OpenAI 兼容，:30001）
#   + mock sglang 服务（规则/引擎优先，闲聊透传与文案润色走本地 LLM，:30000）
#
# 用法：
#   bash deploy/start_mock_stack.sh            # 启动两个服务并健康检查
#   bash deploy/start_mock_stack.sh stop       # 停止两个服务
#   bash deploy/start_mock_stack.sh status     # 健康检查
#
# 说明：真实 sglang 需要 CUDA，Mac 上以 MLX 充当本地推理后端；
# 首次启动会经 hf-mirror.com 下载模型权重（约 1GB），需数分钟。
# MLX 需要访问 Metal GPU，请在正常 shell（非沙箱）中运行本脚本。

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-${REPO_ROOT}/.venv/bin/python}"

# 自动加载 env.local（含 AMAP_API_KEY 等），与 start_carbon_api.sh 一致；缺则跳过
if [[ -f "${REPO_ROOT}/env.local" ]]; then
  # shellcheck disable=SC1090
  set -a; . "${REPO_ROOT}/env.local"; set +a
fi
# 站点源默认：有 AMAP_API_KEY → 真实高德 POI（live）；否则演示站集（demo）。用户显式设置则尊重。
if [[ -z "${EV_STATION_SOURCE:-}" ]]; then
  if [[ -n "${AMAP_API_KEY:-}" ]]; then EV_STATION_SOURCE=live; else EV_STATION_SOURCE=demo; fi
fi

# 润色任务用 0.8B 小模型：事实底稿由本地引擎生成，LLM 只负责改写润色，
# 0.8B-8bit（约 1GB）相比 7B-4bit 生成提速数倍，端到端响应从 ~13s 降至秒级
LLM_MODEL="${MLX_MODEL:-mlx-community/Qwen3.5-0.8B-8bit}"
LLM_PORT="${MLX_PORT:-30001}"
LLM_LOG="${MLX_LOG:-/tmp/mlx_llm.log}"
LLM_PID_FILE="${MLX_PID:-/tmp/mlx_llm.pid}"
LLM_BASE_URL="http://127.0.0.1:${LLM_PORT}"

MOCK_PORT="${MOCK_PORT:-30000}"
MOCK_LOG="${MOCK_LOG:-/tmp/mock_sglang.log}"
MOCK_PID_FILE="${MOCK_PID:-/tmp/mock_sglang.pid}"
MOCK_BASE_URL="http://127.0.0.1:${MOCK_PORT}"

health_check() {
  echo "[mock_stack] MLX LLM ${LLM_BASE_URL}/v1/models"
  curl -sf "${LLM_BASE_URL}/v1/models" >/dev/null && echo "  OK" || { echo "  FAILED"; return 1; }
  echo "[mock_stack] mock sglang ${MOCK_BASE_URL}/health"
  curl -sf "${MOCK_BASE_URL}/health" >/dev/null && echo "  OK" || { echo "  FAILED"; return 1; }
}

stop_all() {
  for f in "${MOCK_PID_FILE}" "${LLM_PID_FILE}"; do
    [[ -f "$f" ]] && kill "$(cat "$f")" 2>/dev/null || true
    rm -f "$f"
  done
  pkill -f "mock_sglang_server.py" 2>/dev/null || true
  pkill -f "mlx_lm server" 2>/dev/null || true
  echo "[mock_stack] 已停止"
}

case "${1:-start}" in
  stop)   stop_all; exit 0 ;;
  status) health_check; exit $? ;;
esac

# 1. MLX 本地 LLM（已在运行则复用）
if curl -sf "${LLM_BASE_URL}/v1/models" >/dev/null 2>&1; then
  echo "[mock_stack] MLX LLM 已在运行（:${LLM_PORT}），复用"
else
  echo "[mock_stack] 启动 MLX LLM（model=${LLM_MODEL} port=${LLM_PORT}）"
  # hf-mirror 不支持 Xet/CAS 通道，禁用后走普通 HTTP 下载；
  # Qwen3/3.5 默认开启 thinking 模式（思考 token 耗尽额度、content 为空），
  # 润色任务无需思考，通过模板参数关闭
  HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}" HF_HUB_DISABLE_XET=1 \
    nohup "${PYTHON_BIN}" -m mlx_lm server \
    --model "${LLM_MODEL}" --host 127.0.0.1 --port "${LLM_PORT}" \
    --chat-template-args '{"enable_thinking": false}' \
    > "${LLM_LOG}" 2>&1 &
  echo $! > "${LLM_PID_FILE}"
  echo "[mock_stack] pid=$(cat "${LLM_PID_FILE}") log=${LLM_LOG}"
fi

# 2. mock sglang（重启以刷新 LLM 接线）
# 站点数据源：EV_STATION_SOURCE=live + AMAP_API_KEY=<高德Web服务Key> 接真实站点，
# 首次成功取数后缓存于 ev_charging/data/charging_stations/（24h TTL，离线可复用）
pkill -f "mock_sglang_server.py" 2>/dev/null || true
sleep 1
echo "[mock_stack] 启动 mock sglang（port=${MOCK_PORT}，LLM=${LLM_BASE_URL}/v1，站点源=${EV_STATION_SOURCE:-demo}）"
MOCK_LLM_BASE_URL="${LLM_BASE_URL}/v1" \
MOCK_LLM_MODEL="${LLM_MODEL}" \
MOCK_LLM_TIMEOUT_S="${MOCK_LLM_TIMEOUT_S:-60}" \
EV_STATION_SOURCE="${EV_STATION_SOURCE:-demo}" \
AMAP_API_KEY="${AMAP_API_KEY:-}" \
  nohup "${PYTHON_BIN}" "${REPO_ROOT}/scripts/mock_sglang_server.py" \
  > "${MOCK_LOG}" 2>&1 &
echo $! > "${MOCK_PID_FILE}"
echo "[mock_stack] pid=$(cat "${MOCK_PID_FILE}") log=${MOCK_LOG}"

# 3. 等待就绪（MLX 首次启动含模型下载，最长等 15 分钟）
echo "[mock_stack] 等待服务就绪（首次运行需下载约 1GB 权重）..."
for i in $(seq 1 180); do
  if curl -sf "${LLM_BASE_URL}/v1/models" >/dev/null 2>&1 \
     && curl -sf "${MOCK_BASE_URL}/health" >/dev/null 2>&1; then
    health_check
    echo "[mock_stack] 就绪：mock=${MOCK_BASE_URL}  LLM=${LLM_BASE_URL}"
    exit 0
  fi
  sleep 5
done

echo "[mock_stack] 超时未就绪，请检查日志: ${LLM_LOG} / ${MOCK_LOG}" >&2
exit 1

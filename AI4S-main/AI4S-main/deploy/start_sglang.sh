#!/usr/bin/env bash
# 启动 sglang 推理服务器（Linux GPU，参数与 `STARTUP.md` Part 3 一致）。
#
# 用法：
#   bash deploy/start_sglang.sh            # 启动并做健康检查
#   bash deploy/start_sglang.sh stop       # 停止
#   bash deploy/start_sglang.sh status     # 健康检查 + 模型列表

set -euo pipefail

MODEL_PATH="${MODEL_PATH:-$HOME/.cache/modelscope/models/Qwen/Qwen3.5-9B}"
HOST="${SGLANG_HOST:-0.0.0.0}"
PORT="${SGLANG_PORT:-30000}"
MEM_FRACTION="${SGLANG_MEM_FRACTION:-0.85}"
LOG_FILE="${SGLANG_LOG:-/tmp/sglang_server.log}"
PID_FILE="${SGLANG_PID:-/tmp/sglang_server.pid}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
BASE_URL="http://127.0.0.1:${PORT}"

health_check() {
  echo "[start_sglang] 健康检查 ${BASE_URL}/health"
  curl -sf "${BASE_URL}/health" >/dev/null && echo "  /health OK" || { echo "  /health FAILED"; return 1; }
  echo "[start_sglang] 模型列表 ${BASE_URL}/v1/models"
  curl -sf "${BASE_URL}/v1/models" || { echo "  /v1/models FAILED"; return 1; }
  echo ""
}

case "${1:-start}" in
  stop)
    if [[ -f "${PID_FILE}" ]]; then
      # kill 主 PID 即可干净关闭 scheduler/detokenizer 子进程（见 `STARTUP.md` Part 3）
      kill "$(cat "${PID_FILE}")" 2>/dev/null || true
      rm -f "${PID_FILE}"
      echo "[start_sglang] 已停止"
    else
      pkill -f "sglang.launch_server" 2>/dev/null || true
      echo "[start_sglang] 无 pid 文件，已按进程名清理"
    fi
    exit 0
    ;;
  status)
    health_check
    exit $?
    ;;
esac

if [[ ! -d "${MODEL_PATH}" ]]; then
  echo "[start_sglang] 模型不存在: ${MODEL_PATH}" >&2
  echo "[start_sglang] 请先执行 bash deploy/setup_sglang.sh" >&2
  exit 1
fi

echo "[start_sglang] 启动 sglang（model=${MODEL_PATH} port=${PORT}）"
nohup "${PYTHON_BIN}" -m sglang.launch_server \
  --model-path "${MODEL_PATH}" \
  --host "${HOST}" \
  --port "${PORT}" \
  --mem-fraction-static "${MEM_FRACTION}" \
  --reasoning-parser qwen3 \
  --tool-call-parser qwen3_coder \
  > "${LOG_FILE}" 2>&1 &
echo $! > "${PID_FILE}"
echo "[start_sglang] pid=$(cat "${PID_FILE}") log=${LOG_FILE}"

# 等待模型加载（9B 模型冷启动约 1-3 分钟）
echo "[start_sglang] 等待服务就绪..."
for i in $(seq 1 60); do
  if curl -sf "${BASE_URL}/health" >/dev/null 2>&1; then
    health_check
    echo "[start_sglang] 服务已就绪: ${BASE_URL}"
    exit 0
  fi
  sleep 5
done

echo "[start_sglang] 超时未就绪，请检查日志: tail -f ${LOG_FILE}" >&2
exit 1

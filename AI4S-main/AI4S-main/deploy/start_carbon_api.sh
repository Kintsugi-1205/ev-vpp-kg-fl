#!/usr/bin/env bash
# 启动 / 停止 / 健康检查碳积分 API（scripts/carbon_api_server.py）。
#
# 用法：
#   bash deploy/start_carbon_api.sh             # 启动（默认后台运行 + 健康检查）
#   bash deploy/start_carbon_api.sh start       # 同上
#   bash deploy/start_carbon_api.sh status      # 健康检查
#   bash deploy/start_carbon_api.sh stop        # 停止
#   bash deploy/start_carbon_api.sh restart     # 重启
#   bash deploy/start_carbon_api.sh foreground  # 前台运行（日志直接到 stdout，调试用）
#
# 启动前自动 source env.local + env.secrets（缺则提示运行 setup_carbon_api.sh）。
# PID 文件 / 日志路径 / 端口均可经环境变量覆盖（见下）。

set -euo pipefail

# Resolve absolute script path BEFORE cd (so $0 / restart works regardless of invocation cwd)
SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

VENV_DIR="${VENV_DIR:-${REPO_ROOT}/.venv}"
PYTHON_BIN="${PYTHON_BIN:-${VENV_DIR}/bin/python}"
ENV_LOCAL="${ENV_LOCAL:-${REPO_ROOT}/env.local}"
ENV_SECRETS="${ENV_SECRETS:-${REPO_ROOT}/env.secrets}"
PORT="${CARBON_API_PORT:-8080}"
HOST="${CARBON_API_HOST:-0.0.0.0}"
PID_FILE="${CARBON_API_PID:-/tmp/carbon_api_server.pid}"
LOG_FILE="${CARBON_API_LOG:-/tmp/carbon_api_server.log}"
BASE_URL="http://127.0.0.1:${PORT}"

# ---------------------------------------------------------------------------
# 加载环境变量（env.local 必须存在；env.secrets 缺则提示先 setup）
# ---------------------------------------------------------------------------
load_env() {
  if [[ ! -f "${ENV_LOCAL}" ]]; then
    echo "[start_carbon_api] 缺 ${ENV_LOCAL}；请先 bash deploy/setup_carbon_api.sh" >&2
    exit 1
  fi
  # shellcheck disable=SC1090
  set -a; . "${ENV_LOCAL}"; set +a
  if [[ -f "${ENV_SECRETS}" ]]; then
    # shellcheck disable=SC1090
    set -a; . "${ENV_SECRETS}"; set +a
  fi
  # 端口可能在 env.local 里被覆盖；重读一次
  PORT="${CARBON_API_PORT:-8080}"
  BASE_URL="http://127.0.0.1:${PORT}"
}

health_check() {
  echo "[start_carbon_api] 健康检查 ${BASE_URL}/healthz"
  if curl -sf "${BASE_URL}/healthz" >/dev/null 2>&1; then
    echo "  /healthz OK"
    return 0
  fi
  echo "  /healthz FAILED" >&2
  return 1
}

# ---------------------------------------------------------------------------
# 子命令分发
# ---------------------------------------------------------------------------
case "${1:-start}" in
  stop)
    if [[ -f "${PID_FILE}" ]]; then
      kill "$(cat "${PID_FILE}")" 2>/dev/null || true
      rm -f "${PID_FILE}"
      echo "[start_carbon_api] 已停止（pid 文件清理）"
    else
      pkill -f "scripts/carbon_api_server.py" 2>/dev/null || true
      echo "[start_carbon_api] 无 pid 文件，已按进程名清理"
    fi
    exit 0
    ;;
  status)
    load_env
    health_check
    exit $?
    ;;
  restart)
    "${SCRIPT_PATH}" stop || true
    "${SCRIPT_PATH}" start
    exit $?
    ;;
  foreground)
    load_env
    echo "[start_carbon_api] 前台运行（Ctrl+C 终止）"
    exec "${PYTHON_BIN}" "${REPO_ROOT}/scripts/carbon_api_server.py"
    ;;
  start) ;;
  *)
    echo "用法: $0 {start|stop|status|restart|foreground}" >&2
    exit 2
    ;;
esac

# ---------------------------------------------------------------------------
# start 主流程
# ---------------------------------------------------------------------------
load_env

if [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "[start_carbon_api] 未找到 ${PYTHON_BIN}；请先 bash deploy/setup_carbon_api.sh" >&2
  exit 1
fi

# 已在运行则直接退出（避免重复启动）
if [[ -f "${PID_FILE}" ]] && kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
  echo "[start_carbon_api] 已在运行（pid $(cat "${PID_FILE}")）"
  exit 0
fi

# 端口被占则退出（防止 uvicorn bind 失败后留在后台）
if command -v lsof >/dev/null 2>&1; then
  LSOK_BIN="$(command -v lsof)"
elif command -v /usr/sbin/lsof >/dev/null 2>&1; then
  LSOK_BIN="/usr/sbin/lsof"
fi
if [[ -n "${LSOK_BIN:-}" ]] && "${LSOK_BIN}" -iTCP:"${PORT}" -sTCP:LISTEN -P -n 2>/dev/null | grep -q .; then
  echo "[start_carbon_api] 端口 ${PORT} 已被占用，停止后重试或换 CARBON_API_PORT" >&2
  "${LSOK_BIN}" -iTCP:"${PORT}" -sTCP:LISTEN -P -n 2>/dev/null | head -3 >&2
  exit 1
fi

echo "[start_carbon_api] 启动 carbon_api_server（host=${HOST} port=${PORT} backend=${LCA_SIG_BACKEND:-hmac} ledger=${LEDGER_BACKEND:-local}）"
# nohup + PID 文件：carbon_api_server 内部 sys.exit(2) 会立即结束（环境校验 fail-fast）
nohup "${PYTHON_BIN}" "${REPO_ROOT}/scripts/carbon_api_server.py" \
  > "${LOG_FILE}" 2>&1 &
PID=$!
echo "${PID}" > "${PID_FILE}"

# 等待最多 30 秒做健康检查（uvicorn 启动 + faster-whisper 首次模型加载冷启动可能 ~10s）
START_TIMEOUT="${START_TIMEOUT:-30}"
ELAPSED=0
while [[ "${ELAPSED}" -lt "${START_TIMEOUT}" ]]; do
  if ! kill -0 "${PID}" 2>/dev/null; then
    echo "[start_carbon_api] 进程已退出，日志尾部：" >&2
    tail -20 "${LOG_FILE}" >&2 || true
    rm -f "${PID_FILE}"
    exit 1
  fi
  if curl -sf "${BASE_URL}/healthz" >/dev/null 2>&1; then
    echo "[start_carbon_api] /healthz OK（pid ${PID}, ${ELAPSED}s, log ${LOG_FILE}）"
    exit 0
  fi
  sleep 1
  ELAPSED=$((ELAPSED + 1))
done

echo "[start_carbon_api] 启动超时（${START_TIMEOUT}s 内 /healthz 未响应），日志尾部：" >&2
tail -20 "${LOG_FILE}" >&2 || true
exit 1

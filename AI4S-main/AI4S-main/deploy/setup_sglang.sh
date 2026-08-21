#!/usr/bin/env bash
# Linux GPU 服务器 sglang 一键安装脚本（AI4S 建设任务三）。
#
# 前置：Ubuntu + NVIDIA 驱动 + CUDA（如 RTX 4090D），python3 >= 3.10。
# 用法：
#   bash deploy/setup_sglang.sh [--model-only]
#     --model-only  跳过 sglang 安装，仅下载模型
#
# 完成后用 deploy/start_sglang.sh 启动服务。

set -euo pipefail

SGLANG_REPO="${SGLANG_REPO:-https://github.com/sgl-project/sglang.git}"
SGLANG_DIR="${SGLANG_DIR:-$HOME/sglang}"
MODEL_ID="${MODEL_ID:-Qwen/Qwen3.5-9B}"
# modelscope 默认缓存位置，与 `STARTUP.md` Part 3 / recsys.yaml 记录一致
MODEL_CACHE="${MODEL_CACHE:-$HOME/.cache/modelscope/models}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

MODEL_ONLY=0
[[ "${1:-}" == "--model-only" ]] && MODEL_ONLY=1

if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "[setup_sglang] 警告：macOS 无 CUDA，sglang GPU 推理无法启动。" >&2
  echo "[setup_sglang] 本机开发请使用 scripts/mock_sglang_server.py 或设置 SGLANG_BASE_URL 指向远程服务器。" >&2
  exit 1
fi

if [[ "${MODEL_ONLY}" -eq 0 ]]; then
  echo "[setup_sglang] 1/3 拉取 sglang 仓库 → ${SGLANG_DIR}"
  if [[ -d "${SGLANG_DIR}/.git" ]]; then
    git -C "${SGLANG_DIR}" pull --ff-only
  else
    git clone --depth 1 "${SGLANG_REPO}" "${SGLANG_DIR}"
  fi

  echo "[setup_sglang] 2/3 安装 sglang[all]（editable，与 `STARTUP.md` Part 3 环境一致）"
  "${PYTHON_BIN}" -m pip install --upgrade pip
  "${PYTHON_BIN}" -m pip install -e "${SGLANG_DIR}/python[all]"
  "${PYTHON_BIN}" -m pip install modelscope
else
  echo "[setup_sglang] 跳过 sglang 安装（--model-only）"
fi

echo "[setup_sglang] 3/3 下载模型 ${MODEL_ID} → ${MODEL_CACHE}/${MODEL_ID}"
"${PYTHON_BIN}" - <<PYEOF
from modelscope import snapshot_download
path = snapshot_download("${MODEL_ID}")
print(f"[setup_sglang] 模型已就绪: {path}")
PYEOF

echo "[setup_sglang] 完成。启动服务："
echo "  bash deploy/start_sglang.sh"

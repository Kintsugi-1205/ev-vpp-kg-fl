#!/usr/bin/env bash
# 将仓库内 nanobot_workspace/ 同步到 ~/.nanobot/workspace/，并按当前机器
# 替换 SKILL.md 中的 ${AI4S_ROOT} / ${AI4S_PYTHON} 路径占位符。
#
# 用法：
#   scripts/install_nanobot_workspace.sh
#   AI4S_ROOT=/root/AI4S AI4S_PYTHON=/root/autodl-tmp/envs/sglang13/bin/python \
#     scripts/install_nanobot_workspace.sh
#
# 默认值：
#   - macOS:  AI4S_ROOT=仓库根目录, AI4S_PYTHON=仓库 .venv/bin/python（缺失回退 python3）
#   - Linux:  AI4S_ROOT=/root/AI4S, AI4S_PYTHON=/root/autodl-tmp/envs/sglang13/bin/python
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${REPO_ROOT}/deploy/nanobot_workspace"
DEST="${NANOBOT_WORKSPACE:-${HOME}/.nanobot/workspace}"

if [[ ! -d "${SRC}" ]]; then
  echo "错误：未找到 ${SRC}（请先解包 nanobot-ws.tar.gz 到 deploy/nanobot_workspace/）" >&2
  exit 1
fi

# 按平台确定默认路径
if [[ -z "${AI4S_ROOT:-}" || -z "${AI4S_PYTHON:-}" ]]; then
  case "$(uname -s)" in
    Darwin)
      AI4S_ROOT="${AI4S_ROOT:-${REPO_ROOT}}"
      if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
        AI4S_PYTHON="${AI4S_PYTHON:-${REPO_ROOT}/.venv/bin/python}"
      else
        AI4S_PYTHON="${AI4S_PYTHON:-$(command -v python3)}"
      fi
      ;;
    *)
      AI4S_ROOT="${AI4S_ROOT:-/root/AI4S}"
      AI4S_PYTHON="${AI4S_PYTHON:-/root/autodl-tmp/envs/sglang13/bin/python}"
      ;;
  esac
fi

echo "AI4S_ROOT   = ${AI4S_ROOT}"
echo "AI4S_PYTHON = ${AI4S_PYTHON}"
echo "DEST        = ${DEST}"

mkdir -p "${DEST}"
rsync -a --exclude='.git' "${SRC}/" "${DEST}/"

# 替换 SKILL.md（及其他 md）中的占位符为实际路径
find "${DEST}" -name '*.md' -type f | while read -r f; do
  # 使用 | 作为分隔符避免路径中的 / 冲突
  sed -i.bak \
    -e "s|\${AI4S_ROOT}|${AI4S_ROOT}|g" \
    -e "s|\${AI4S_PYTHON}|${AI4S_PYTHON}|g" \
    "${f}"
  rm -f "${f}.bak"
done

echo "已安装 workspace 到 ${DEST}："
find "${DEST}/skills" -name SKILL.md | sort

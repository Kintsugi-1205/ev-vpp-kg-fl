#!/usr/bin/env bash
# 构建 nanobot 官方 WebUI 的 AI4S EV 定制版并替换安装包 dist（幂等可重放）。
#
# 步骤：
#   1. clone/fetch HKUDS/nanobot 至 $NANOBOT_SRC，checkout $NANOBOT_TAG；
#   2. 复制 deploy/webui_overlay/ 新组件进 webui/src/；
#   3. 应用 deploy/webui_patches/apply_source_edits.py（对既有文件的最小编辑）；
#   4. npm install && npm run build（产物在 <src>/nanobot/web/dist）；
#   5. 备份安装包原始 dist 一次（dist.orig），再替换为定制产物。
#
# 用法：
#   bash deploy/build_nanobot_webui.sh
#   NANOBOT_TAG=v0.3.0 NANOBOT_SRC=~/Code/ai4s/nanobot-src bash deploy/build_nanobot_webui.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NANOBOT_SRC="${NANOBOT_SRC:-$HOME/Code/ai4s/nanobot-src}"
NANOBOT_TAG="${NANOBOT_TAG:-v0.3.0}"
NANOBOT_REPO="https://github.com/HKUDS/nanobot"
SITE_DIST="${SITE_DIST:-$HOME/.nanobot-venv/lib/python3.12/site-packages/nanobot/web/dist}"

echo "[1/5] 准备 nanobot 源码 ($NANOBOT_TAG) -> $NANOBOT_SRC"
if [ -d "$NANOBOT_SRC/.git" ]; then
  git -C "$NANOBOT_SRC" fetch --depth 1 origin "tag" "$NANOBOT_TAG" 2>/dev/null || true
else
  git clone --depth 1 --branch "$NANOBOT_TAG" "$NANOBOT_REPO" "$NANOBOT_SRC"
fi
git -C "$NANOBOT_SRC" checkout -q "$NANOBOT_TAG"
# 从 tag 还原既有源码，保证每次从净源重放编辑（overlay 新文件不受影响）
git -C "$NANOBOT_SRC" checkout -q "$NANOBOT_TAG" -- webui/src

echo "[2/5] 复制 overlay 新组件"
cp -R "$REPO_ROOT/deploy/webui_overlay/src/" "$NANOBOT_SRC/webui/src/"

echo "[3/5] 应用源码最小编辑"
python3 "$REPO_ROOT/deploy/webui_patches/apply_source_edits.py" "$NANOBOT_SRC"

echo "[4/5] npm install && npm run build"
cd "$NANOBOT_SRC/webui"
npm install --no-fund --no-audit
npm run build

BUILD_DIST="$NANOBOT_SRC/nanobot/web/dist"
if [ ! -f "$BUILD_DIST/index.html" ]; then
  echo "error: 构建产物缺失 $BUILD_DIST/index.html" >&2
  exit 1
fi

echo "[5/5] 替换安装包 dist -> $SITE_DIST"
if [ ! -d "$SITE_DIST" ]; then
  echo "error: 未找到安装包 dist：$SITE_DIST（请确认 nanobot-ai 已安装）" >&2
  exit 1
fi
if [ ! -d "$SITE_DIST.orig" ]; then
  cp -R "$SITE_DIST" "$SITE_DIST.orig"
  echo "  已备份原始 dist -> $SITE_DIST.orig"
fi
rm -rf "$SITE_DIST"
cp -R "$BUILD_DIST" "$SITE_DIST"

echo
echo "完成。请重启 nanobot webui 生效："
echo "  pkill -f 'nanobot webui' 2>/dev/null; ~/.nanobot-venv/bin/nanobot webui"
echo "还原原始前端：rm -rf '$SITE_DIST' && cp -R '$SITE_DIST.orig' '$SITE_DIST'"

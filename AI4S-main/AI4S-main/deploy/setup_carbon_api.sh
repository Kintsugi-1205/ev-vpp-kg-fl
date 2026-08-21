#!/usr/bin/env bash
# 碳积分 API 服务一键安装脚本（AI4S 建设任务三）。
#
# 前置：项目根目录已克隆；本机有 python3 ≥ 3.10 与 openssl。
# 用法：
#   bash deploy/setup_carbon_api.sh
#     1) 确认 .venv 存在（不存在则 python3 -m venv .venv）
#     2) .venv 内 pip install -r requirements.txt
#     3) 若 env.secrets 缺失或不含 LCA_SIGNING_KEY：
#        - HMAC 后端：openssl rand -hex 32 生成并写入 env.secrets（chmod 600）
#        - PKI 后端（LCA_SIG_BACKEND=pki）：生成 ECDSA-P256 密钥对，
#          PEM inline 化后写入 env.secrets 的 LCA_SIGNING_KEY_PEM /
#          LCA_VERIFY_PUBKEY_PEM；同时保留 lca_signing_key.pem /
#          lca_verify_pubkey.pem 文件以便 KMS/HSM 转储
#
# 幂等：env.secrets 已含目标 KEY 时跳过生成；多次运行安全。
# 危险：env.secrets 含真实密钥（已 .gitignore），勿入库勿外发。

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

VENV_DIR="${VENV_DIR:-${REPO_ROOT}/.venv}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
ENV_SECRETS="${ENV_SECRETS:-${REPO_ROOT}/env.secrets}"
ENV_LOCAL="${ENV_LOCAL:-${REPO_ROOT}/env.local}"

# 后端开关（默认 hmac；外部已设 LCA_SIG_BACKEND=pki 时切 PKI 分支）
SIG_BACKEND="${LCA_SIG_BACKEND:-hmac}"

echo "[setup_carbon_api] REPO_ROOT=${REPO_ROOT}"
echo "[setup_carbon_api] VENV_DIR=${VENV_DIR}"
echo "[setup_carbon_api] SIG_BACKEND=${SIG_BACKEND}"

# ---------------------------------------------------------------------------
# 1) .venv + 依赖
# ---------------------------------------------------------------------------
if [[ ! -d "${VENV_DIR}" ]]; then
  echo "[setup_carbon_api] 1/3 创建虚拟环境 ${VENV_DIR}"
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
else
  echo "[setup_carbon_api] 1/3 虚拟环境已存在，跳过创建"
fi

echo "[setup_carbon_api] 2/3 pip install -r requirements.txt"
"${VENV_DIR}/bin/python" -m pip install --upgrade pip >/dev/null
"${VENV_DIR}/bin/python" -m pip install -r "${REPO_ROOT}/requirements.txt"

# ---------------------------------------------------------------------------
# 3) env.secrets 生成（HMAC / PKI 分支）
# ---------------------------------------------------------------------------
_has_secret=0
if [[ -f "${ENV_SECRETS}" ]]; then
  if grep -q "^export LCA_SIGNING_KEY=" "${ENV_SECRETS}" 2>/dev/null \
     || grep -q "^export LCA_SIGNING_KEY_PEM=" "${ENV_SECRETS}" 2>/dev/null; then
    _has_secret=1
  fi
fi
if [[ "${_has_secret}" -eq 1 ]]; then
  echo "[setup_carbon_api] 3/3 env.secrets 已含签名密钥，跳过生成"
  echo "[setup_carbon_api] 完成。启动：bash deploy/start_carbon_api.sh"
  exit 0
fi

echo "[setup_carbon_api] 3/3 生成 env.secrets（backend=${SIG_BACKEND}）"
{
  echo "# 由 deploy/setup_carbon_api.sh 自动生成；含真实密钥，勿入库。"
  echo "# 生成时间：$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo ""
} > "${ENV_SECRETS}"

if [[ "${SIG_BACKEND}" == "pki" ]]; then
  PRIV_PEM="${REPO_ROOT}/lca_signing_key.pem"
  PUB_PEM="${REPO_ROOT}/lca_verify_pubkey.pem"
  echo "[setup_carbon_api] 生成 ECDSA-P256 密钥对（KMS 生产请替换）"
  openssl ecparam -name prime256v1 -genkey -noout -out "${PRIV_PEM}"
  openssl ec -in "${PRIV_PEM}" -pubout -out "${PUB_PEM}" >/dev/null 2>&1
  PRIV_INLINE="$(tr -d '\n' < "${PRIV_PEM}")"
  PUB_INLINE="$(tr -d '\n' < "${PUB_PEM}")"
  {
    echo "export LCA_SIG_BACKEND=pki"
    echo "export LCA_SIGNING_KEY_PEM='${PRIV_INLINE}'"
    echo "export LCA_VERIFY_PUBKEY_PEM='${PUB_INLINE}'"
  } >> "${ENV_SECRETS}"
  chmod 600 "${PRIV_PEM}" "${ENV_SECRETS}"
  echo "[setup_carbon_api] 私钥：${PRIV_PEM}（已 chmod 600；生产应转储到 KMS/HSM 后删除本机副本）"
  echo "[setup_carbon_api] 公钥：${PUB_PEM}（可公开发布 / 嵌入验签方）"
elif [[ "${SIG_BACKEND}" == "hmac" ]]; then
  KEY="$(openssl rand -hex 32)"
  {
    echo "export LCA_SIG_BACKEND=hmac"
    echo "export LCA_SIGNING_KEY='${KEY}'"
  } >> "${ENV_SECRETS}"
  chmod 600 "${ENV_SECRETS}"
  echo "[setup_carbon_api] LCA_SIGNING_KEY 已生成（HMAC-SHA256，64 hex 字符）"
else
  echo "[setup_carbon_api] FATAL: LCA_SIG_BACKEND='${SIG_BACKEND}' 未知（合法值：hmac / pki）" >&2
  rm -f "${ENV_SECRETS}"
  exit 2
fi

# 首次运行时若 env.local 不存在，从 deploy/env.example 拷贝
if [[ ! -f "${ENV_LOCAL}" ]]; then
  echo "[setup_carbon_api] 首次部署：复制 deploy/env.example → env.local"
  cp "${REPO_ROOT}/deploy/env.example" "${ENV_LOCAL}"
fi

echo ""
echo "[setup_carbon_api] 完成。env.secrets 已 chmod 600，未入库。"
echo "[setup_carbon_api] 启动：bash deploy/start_carbon_api.sh"

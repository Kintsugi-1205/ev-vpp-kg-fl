"""轻量碳积分 API 服务 — 供 nanobot 官方 WebUI 定制前端 fetch。

挂载 api/carbon_api（碳积分）、api/tts_api（edge-tts 语音合成）、
api/stt_api（faster-whisper 语音识别）与 api/trip_api（行程闭环：
碳核算→存证→积分），CORS 放行 nanobot WebUI 来源（127.0.0.1:8765）。

Run:
    .venv/bin/python scripts/carbon_api_server.py          # 默认 0.0.0.0:8080
    CARBON_API_PORT=8081 .venv/bin/python scripts/carbon_api_server.py

Test:
    curl 'http://127.0.0.1:8080/api/carbon/summary?user=demo_user'
    curl 'http://127.0.0.1:8080/healthz'
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

# 仓库根目录入 sys.path（脚本直跑时 import infrastructure.api/carbon_trust 需要）
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from infrastructure.api.ar_api import router as ar_router
from infrastructure.api.carbon_api import init_dependencies, router as carbon_router
from infrastructure.api.stt_api import router as stt_router
from infrastructure.api.trip_api import init_trip_dependencies, router as trip_router
from infrastructure.api.tts_api import router as tts_router

# nanobot 官方 WebUI 的浏览器来源
ALLOWED_ORIGINS = [
    "http://127.0.0.1:8765",
    "http://localhost:8765",
]


def create_app(ledger_path: str | None = None) -> FastAPI:
    """构造 app（测试可传临时账本路径）。"""
    app = FastAPI(title="VPP-EV Carbon Points API", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    if ledger_path is not None:
        init_dependencies(ledger_path=ledger_path)
        # 测试模式：trip 注册表/块账本与临时账本同目录隔离
        _trip_base = Path(ledger_path).parent
        init_trip_dependencies(
            registry_dir=str(_trip_base / "credit_registry"),
            chain_path=str(_trip_base / "anchor_chain.jsonl"),
        )
    else:
        # 账本路径相对仓库根，脚本可在任意 cwd 启动
        init_dependencies(
            ledger_path=str(_REPO_ROOT / "carbon_trust/trust/credit_registry/points_ledger.jsonl")
        )
        init_trip_dependencies(
            registry_dir=str(_REPO_ROOT / "carbon_trust/trust/credit_registry"),
            chain_path=str(_REPO_ROOT / "carbon_trust/trust/credit_registry/anchor_chain.jsonl"),
        )

    # C9: 启动注入 ForecastCIProvider（包装 carbon_trust.forecast forecaster），
    # 让推荐链路 / 行程闭环核算由真实 24h CI 预测背书（替代 TariffBased 查表）。
    # 失败回退查表（TariffBasedCIProvider），不阻断服务。
    try:
        from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
        from ev_charging.recsys.ci_forecast import set_provider, ForecastCIProvider
        set_provider(ForecastCIProvider(CarbonIntensityForecaster()))
        app.state.ci_provider = "forecast"
    except (ImportError, AttributeError, RuntimeError) as e:
        logging.getLogger("carbon_api_server").warning(
            "CI 预测器加载失败，回退 TariffBased 查表：%s", e
        )
        app.state.ci_provider = "tariff"

    app.include_router(carbon_router, prefix="/api")
    app.include_router(tts_router, prefix="/api")
    app.include_router(stt_router, prefix="/api")
    app.include_router(trip_router, prefix="/api")
    app.include_router(ar_router, prefix="/api")

    @app.get("/healthz")
    def healthz() -> dict:
        return {
            "status": "ok",
            "service": "carbon-api",
            "ci_provider": getattr(app.state, "ci_provider", "tariff"),
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    from infrastructure.api.stt_api import preload_asr

    # ---- 启动前环境校验（缺即 fail-fast，避免运行时第一个签名请求才爆）----------
    _backend = os.environ.get("LCA_SIG_BACKEND", "hmac").lower()
    _ledger = os.environ.get("LEDGER_BACKEND", "local").lower()

    if _backend == "hmac":
        _key = os.environ.get("LCA_SIGNING_KEY", "")
        if not _key:
            sys.stderr.write(
                "[carbon_api_server] FATAL: LCA_SIGNING_KEY 未配置。\n"
                "  生成：openssl rand -hex 32\n"
                "  注入：写入 env.secrets（已 gitignore）后 'set -a; . ./env.local; . ./env.secrets; set +a'\n"
                "  或直接：export LCA_SIGNING_KEY=\"<key>\"\n"
            )
            sys.exit(2)
        if len(_key) < 32:
            sys.stderr.write(
                f"[carbon_api_server] FATAL: LCA_SIGNING_KEY 长度 {len(_key)} < 32。\n"
                "  生成：openssl rand -hex 32\n"
            )
            sys.exit(2)
    elif _backend == "pki":
        _missing = [
            v for v in ("LCA_SIGNING_KEY_PEM", "LCA_VERIFY_PUBKEY_PEM")
            if not os.environ.get(v)
        ]
        if _missing:
            sys.stderr.write(
                f"[carbon_api_server] FATAL: LCA_SIG_BACKEND=pki 但缺少 {_missing}。\n"
                "  生成：openssl ecparam -name prime256v1 -genkey -noout -out lca_signing_key.pem &&\n"
                "        openssl ec -in lca_signing_key.pem -pubout -out lca_verify_pubkey.pem\n"
                "  注入：export LCA_SIGNING_KEY_PEM=\"$(tr -d '\\n' < lca_signing_key.pem)\" 等\n"
            )
            sys.exit(2)
    else:
        sys.stderr.write(
            f"[carbon_api_server] FATAL: LCA_SIG_BACKEND={_backend!r} 未知（合法值：hmac / pki）。\n"
        )
        sys.exit(2)

    if _ledger == "fabric":
        _missing = [
            v for v in (
                "FABRIC_ENDPOINT", "FABRIC_MSP_ID", "FABRIC_CERT",
                "FABRIC_KEY", "FABRIC_TLS_ROOT",
            )
            if not os.environ.get(v)
        ]
        if _missing:
            sys.stderr.write(
                f"[carbon_api_server] FATAL: LEDGER_BACKEND=fabric 但缺少 {_missing}。\n"
                "  参考 deploy/env.example 的 FABRIC_* 段；本地模式请改 LEDGER_BACKEND=local。\n"
            )
            sys.exit(2)

    sys.stderr.write(
        f"[carbon_api_server] env ok: backend={_backend} ledger={_ledger} "
        f"trip_mode={os.environ.get('TRIP_MODE', 'auto')}\n"
    )

    # 后台预热 whisper，避免首个 /api/stt 请求卡在模型加载（测试不受影响）
    preload_asr()

    port = int(os.environ.get("CARBON_API_PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)

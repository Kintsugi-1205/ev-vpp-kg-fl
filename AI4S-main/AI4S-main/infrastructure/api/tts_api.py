"""语音合成 HTTP API — 薄封装 ev_charging.recsys.modal.tts（edge-tts）。

单端点挂载到 APIRouter（tags=["tts"]），由 scripts/carbon_api_server.py
以 /api 前缀接入，供 nanobot WebUI 定制前端的朗读按钮调用：
- POST /tts {text, voice?} → audio/mpeg（edge-tts 不可用或合成失败 → 503，
  前端捕获后降级浏览器 speechSynthesis）

端点为同步 def：TTS.synthesize 内部使用 asyncio.run，
由 FastAPI 线程池执行可避免嵌套事件循环冲突。
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from ev_charging.recsys.modal.tts import TTS, VOICE_ZH

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tts"])

# 单条合成文本上限（朗读推荐话术足够，防滥用）
_MAX_TEXT_LEN = 600

_tts: Optional[TTS] = None


def _get_tts() -> TTS:
    global _tts
    if _tts is None:
        _tts = TTS()
    return _tts


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=_MAX_TEXT_LEN)
    voice: Optional[str] = Field(default=None, description=f"edge-tts 音色，默认 {VOICE_ZH}")


@router.post("/tts")
def synthesize_speech(req: TtsRequest) -> Response:
    """文本 → MP3 音频；edge-tts 缺失/离线时返回 503。"""
    tts = _get_tts()
    if not tts.available:
        raise HTTPException(status_code=503, detail="edge-tts 未安装，TTS 不可用")
    try:
        audio = tts.synthesize(req.text, voice=req.voice)
    except Exception as exc:  # 网络失败等运行时错误统一 503
        logger.warning("TTS synthesis failed: %s", exc)
        raise HTTPException(status_code=503, detail=f"TTS 合成失败: {exc}") from exc
    if not audio:
        raise HTTPException(status_code=503, detail="TTS 合成结果为空")
    return Response(content=audio, media_type="audio/mpeg")

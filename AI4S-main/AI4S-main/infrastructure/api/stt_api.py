"""语音识别 HTTP API — 薄封装 ev_charging.recsys.modal.asr（faster-whisper）。

单端点挂载到 APIRouter（tags=["stt"]），由 scripts/carbon_api_server.py
以 /api 前缀接入，供 nanobot WebUI 定制前端的麦克风按钮调用：
- POST /stt multipart {audio: 录音文件} → {"text": 转写文本}
  （faster-whisper 不可用 → 503，前端提示语音输入不可用）

浏览器 SpeechRecognition 依赖 Google 语音服务在国内网络不可达，
故语音输入统一走本地 whisper 推理：MediaRecorder 录音（webm/opus，
faster-whisper 经 PyAV 可直接解码）上传本端点转写。

端点为同步 def：whisper CPU 推理阻塞，由 FastAPI 线程池执行。
模型懒加载（首次请求约数秒），加载失败不影响其余端点。
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

from fastapi import APIRouter, HTTPException, UploadFile

from ev_charging.recsys.modal.asr import ASR

logger = logging.getLogger(__name__)

router = APIRouter(tags=["stt"])

# 单段录音上限 10 MB（约几分钟 opus，语音输入短句足够，防滥用）
_MAX_AUDIO_BYTES = 10 * 1024 * 1024

# whisper 简体中文引导（默认输出偏繁体，用简体 prompt 纠偏）
_ZH_PROMPT = "以下是普通话的句子，请使用简体中文。"

_asr: Optional[ASR] = None
_asr_lock = threading.Lock()


def _get_asr() -> ASR:
    """懒加载单例（base 模型，CPU int8）；加锁防并发重复加载。"""
    global _asr
    if _asr is None:
        with _asr_lock:
            if _asr is None:
                _asr = ASR(model_size="base")
    return _asr


def preload_asr() -> None:
    """后台线程预热 whisper 模型，避免首个 /stt 请求卡在模型加载。"""
    threading.Thread(target=_get_asr, name="stt-preload", daemon=True).start()


@router.post("/stt")
def transcribe_speech(audio: UploadFile) -> dict:
    """录音文件 → 转写文本；faster-whisper 缺失/失败时返回 503。"""
    asr = _get_asr()
    if not asr.available:
        raise HTTPException(status_code=503, detail="faster-whisper 未安装，STT 不可用")
    audio_bytes = audio.file.read(_MAX_AUDIO_BYTES + 1)
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="录音内容为空")
    if len(audio_bytes) > _MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="录音过长（上限 10MB）")
    try:
        text = asr.transcribe(
            audio_bytes=audio_bytes, language="zh", initial_prompt=_ZH_PROMPT
        )
    except Exception as exc:  # 解码/推理失败统一 503
        logger.warning("STT transcription failed: %s", exc)
        raise HTTPException(status_code=503, detail=f"STT 转写失败: {exc}") from exc
    return {"text": text.strip()}

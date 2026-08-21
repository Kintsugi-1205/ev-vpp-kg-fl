"""Speech-to-text (ASR) using faster-whisper.

Provides audio transcription for the voice recommendation endpoint.
Falls back to a no-op stub if faster-whisper is not installed.

Usage:
    from ev_charging.recsys.modal.asr import ASR

    asr = ASR()
    text = asr.transcribe("audio.wav")
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from faster_whisper import WhisperModel
    HAVE_WHISPER = True
except ImportError:
    HAVE_WHISPER = False
    logger.info("faster-whisper not installed. ASR will use stub mode.")


class ASR:
    """Automatic Speech Recognition using faster-whisper.

    Supports:
    - WAV, MP3, FLAC, OGG audio formats
    - Chinese + English language detection
    - Streaming transcription for long audio
    """

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
    ):
        """Initialize ASR.

        Args:
            model_size: Whisper model size (tiny/base/small/medium/large-v3)
            device: "cpu" or "cuda"
            compute_type: "int8" for CPU, "float16" for GPU
        """
        self._model: Optional[object] = None
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type

        if HAVE_WHISPER:
            logger.info("Loading Whisper model: %s (%s/%s)", model_size, device, compute_type)
            try:
                # 已缓存时跳过 HuggingFace Hub 在线校验（弱网下重试可拖慢至分钟级）
                self._model = WhisperModel(
                    model_size, device=device, compute_type=compute_type,
                    local_files_only=True,
                )
            except Exception:
                logger.info("Local cache miss, downloading model: %s", model_size)
                try:
                    self._model = WhisperModel(
                        model_size, device=device, compute_type=compute_type
                    )
                except Exception as exc:
                    # 下载失败（无网络等）降级 stub，available=False
                    logger.warning("Whisper model load failed, ASR stub mode: %s", exc)
                    self._model = None

    @property
    def available(self) -> bool:
        return self._model is not None

    def transcribe(
        self,
        audio_path: Optional[str] = None,
        audio_bytes: Optional[bytes] = None,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
    ) -> str:
        """Transcribe audio to text.

        Args:
            audio_path: Path to audio file
            audio_bytes: Raw audio bytes
            language: Force language ("zh", "en", None=auto-detect)
            initial_prompt: Optional prompt to bias decoding (e.g. force
                simplified Chinese, whisper defaults to traditional)

        Returns:
            Transcribed text
        """
        if not self.available:
            logger.warning("ASR not available (install faster-whisper)")
            return ""

        if audio_bytes:
            audio_path = io.BytesIO(audio_bytes)

        segments, info = self._model.transcribe(
            audio_path,
            language=language,
            initial_prompt=initial_prompt,
            beam_size=5,
            vad_filter=True,
        )

        text_parts = []
        for segment in segments:
            text_parts.append(segment.text.strip())

        result = " ".join(text_parts)
        logger.info(
            "ASR: lang=%s, prob=%.2f, text=%s",
            info.language, info.language_probability, result[:50],
        )
        return result

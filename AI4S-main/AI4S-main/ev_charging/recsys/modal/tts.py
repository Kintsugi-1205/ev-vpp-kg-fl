"""Text-to-speech (TTS) using edge-tts.

Provides speech synthesis for voice recommendation responses.
Uses Microsoft Edge's free TTS API (high quality, no API key needed).

Usage:
    from ev_charging.recsys.modal.tts import TTS

    tts = TTS()
    audio_bytes = tts.synthesize("推荐你去南京路充电站")
"""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Optional

logger = logging.getLogger(__name__)

try:
    import edge_tts
    HAVE_TTS = True
except ImportError:
    HAVE_TTS = False
    logger.info("edge-tts not installed. TTS will use stub mode.")


# Default voices
VOICE_ZH = "zh-CN-XiaoxiaoNeural"    # 中文女声 (自然)
VOICE_EN = "en-US-AriaNeural"         # 英文女声


class TTS:
    """Text-to-Speech using edge-tts (Microsoft Edge TTS).

    Features:
    - High quality neural voices
    - Chinese + English support
    - No API key required
    - Async synthesis
    """

    def __init__(
        self,
        voice: str = VOICE_ZH,
        rate: str = "+0%",
        volume: str = "+0%",
    ):
        """Initialize TTS.

        Args:
            voice: Voice name (default: zh-CN-XiaoxiaoNeural)
            rate: Speech rate adjustment (e.g., "+10%", "-20%")
            volume: Volume adjustment
        """
        self._voice = voice
        self._rate = rate
        self._volume = volume

    @property
    def available(self) -> bool:
        return HAVE_TTS

    def synthesize(self, text: str, voice: Optional[str] = None) -> bytes:
        """Synthesize text to audio bytes (MP3).

        Args:
            text: Text to speak
            voice: Override voice (default: self._voice)

        Returns:
            MP3 audio bytes
        """
        if not self.available:
            logger.warning("TTS not available (install edge-tts)")
            return b""

        return asyncio.run(self._async_synthesize(text, voice))

    async def _async_synthesize(self, text: str, voice: Optional[str] = None) -> bytes:
        """Async synthesis implementation."""
        v = voice or self._voice
        communicate = edge_tts.Communicate(
            text, v, rate=self._rate, volume=self._volume
        )

        buffer = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buffer.write(chunk["data"])

        audio_bytes = buffer.getvalue()
        logger.info("TTS: %d chars → %d bytes audio (voice=%s)", len(text), len(audio_bytes), v)
        return audio_bytes

    def synthesize_streaming(self, text: str, voice: Optional[str] = None) -> tuple[bytes, float, float]:
        """流式合成，返回 (音频, 首包延迟ms, 整段延迟ms)。

        首包延迟 = 第一个 audio chunk 到达时间（用户感知到声音的时刻）；
        整段延迟 = 全部音频合成完毕时间。流式合成让客户端可以在首包后即开始
        播放，显著降低用户感知延迟。
        """
        if not self.available:
            logger.warning("TTS not available (install edge-tts)")
            return b"", 0.0, 0.0
        return asyncio.run(self._async_synthesize_streaming(text, voice))

    async def _async_synthesize_streaming(
        self, text: str, voice: Optional[str] = None
    ) -> tuple[bytes, float, float]:
        v = voice or self._voice
        communicate = edge_tts.Communicate(
            text, v, rate=self._rate, volume=self._volume
        )
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        first_ms: float | None = None
        buffer = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                if first_ms is None:
                    first_ms = (loop.time() - t0) * 1000
                buffer.write(chunk["data"])
        full_ms = (loop.time() - t0) * 1000
        if first_ms is None:
            first_ms = full_ms
        return buffer.getvalue(), round(first_ms, 2), round(full_ms, 2)

    def synthesize_to_file(self, text: str, path: str, voice: Optional[str] = None) -> bool:
        """Synthesize and save to file.

        Args:
            text: Text to speak
            path: Output file path (.mp3)
            voice: Override voice

        Returns:
            True if successful
        """
        audio = self.synthesize(text, voice)
        if audio:
            Path(path).write_bytes(audio)
            return True
        return False

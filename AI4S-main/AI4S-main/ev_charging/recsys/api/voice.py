"""Voice endpoint: ASR → Chat → TTS.

Accepts audio input, transcribes it, runs the chat recommendation
engine, and returns audio response.

Usage:
    # Start server
    .sglang-env/bin/uvicorn recsys.api.voice:app --host 0.0.0.0 --port 8002

    # Test with audio file
    curl -X POST http://localhost:8002/voice \
      -F "audio=@recording.wav" \
      -F "session_id=user_001"
"""

from __future__ import annotations

import io
import logging
from typing import Optional

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import Response

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="VPP-EV Voice Charging Assistant",
    description="Voice-in → recommendation → voice-out",
    version="0.1.0",
)

# Lazy-initialized singletons
_asr = None
_tts = None


def _get_asr():
    global _asr
    if _asr is None:
        from ev_charging.recsys.modal.asr import ASR
        _asr = ASR()
    return _asr


def _get_tts():
    global _tts
    if _tts is None:
        from ev_charging.recsys.modal.tts import TTS
        _tts = TTS()
    return _tts


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@app.post("/voice")
async def voice_recommendation(
    audio: UploadFile = File(..., description="Audio file (WAV/MP3/FLAC)"),
    session_id: str = Form("default"),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None),
    response_type: str = Form("audio", description="Response type: 'audio' or 'text'"),
):
    """Voice charging recommendation.

    Flow: Audio → ASR → Chat → TTS → Audio
    """
    # Step 1: Read audio
    audio_bytes = await audio.read()
    logger.info("Received audio: %d bytes, type=%s", len(audio_bytes), audio.content_type)

    # Step 2: Transcribe
    asr = _get_asr()
    if not asr.available:
        return Response(
            content='{"error": "ASR not available. Install faster-whisper."}',
            media_type="application/json",
            status_code=503,
        )

    text = asr.transcribe(audio_bytes=audio_bytes)
    if not text.strip():
        return Response(
            content='{"error": "Could not transcribe audio. Please try again."}',
            media_type="application/json",
            status_code=400,
        )

    logger.info("Transcribed: %s", text)

    # Step 3: Chat recommendation
    from ev_charging.recsys.api.chat import _fallback_chat

    location = None
    if latitude is not None and longitude is not None:
        location = (latitude, longitude)

    result = _fallback_chat(text, session_id, location)
    response_text = result["response"]

    # Step 4: Return audio or text
    if response_type == "text":
        import json
        return Response(
            content=json.dumps({
                "transcription": text,
                "response": response_text,
                "recommendations": result.get("recommendations", []),
            }, ensure_ascii=False),
            media_type="application/json",
        )

    # Synthesize speech
    tts = _get_tts()
    if not tts.available:
        # Return text if TTS unavailable
        import json
        return Response(
            content=json.dumps({
                "transcription": text,
                "response": response_text,
                "tts_available": False,
            }, ensure_ascii=False),
            media_type="application/json",
        )

    audio_out = tts.synthesize(response_text)
    return Response(content=audio_out, media_type="audio/mpeg")


@app.post("/voice/text")
async def voice_from_text(
    message: str = Form(..., description="Text message"),
    session_id: str = Form("default"),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None),
):
    """Text-in → recommendation → audio-out (no ASR needed)."""
    from ev_charging.recsys.api.chat import _fallback_chat

    location = None
    if latitude is not None and longitude is not None:
        location = (latitude, longitude)

    result = _fallback_chat(message, session_id, location)
    response_text = result["response"]

    tts = _get_tts()
    if not tts.available:
        import json
        return Response(
            content=json.dumps({"response": response_text}, ensure_ascii=False),
            media_type="application/json",
        )

    audio_out = tts.synthesize(response_text)
    return Response(content=audio_out, media_type="audio/mpeg")


@app.get("/health")
async def health():
    """Check ASR/TTS availability."""
    asr = _get_asr()
    tts = _get_tts()
    return {
        "asr_available": asr.available,
        "tts_available": tts.available,
    }

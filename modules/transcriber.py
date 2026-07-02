"""Transcribes voice notes using faster-whisper (local, CPU)."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

_MODEL_NAME = os.getenv("WHISPER_MODEL", "small")
_model = None
_model_lock = asyncio.Lock()


def _load_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        log.info("Cargando modelo whisper '%s'...", _MODEL_NAME)
        _model = WhisperModel(_MODEL_NAME, device="cpu", compute_type="int8")
        log.info("Modelo whisper cargado")
    return _model


def _transcribe_sync(audio_path: str) -> str:
    model = _load_model()
    segments, _info = model.transcribe(audio_path, vad_filter=True)
    return " ".join(seg.text.strip() for seg in segments).strip()


async def transcribe(audio_path: Path) -> str:
    # The model is not thread-safe and loading is expensive; serialize access
    async with _model_lock:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _transcribe_sync, str(audio_path))

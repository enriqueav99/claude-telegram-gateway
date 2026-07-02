"""Síntesis de voz local con Piper para responder a notas de voz."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

log = logging.getLogger(__name__)

_VOICE_MODEL = os.path.expanduser(
    os.getenv(
        "PIPER_VOICE",
        "~/.local/share/piper-voices/es_ES-davefx-medium.onnx",
    )
)
MAX_TTS_CHARS = 2000

_voice = None
_lock = asyncio.Lock()


def _load_voice():
    global _voice
    if _voice is None:
        from piper import PiperVoice

        log.info("Cargando voz piper '%s'...", _VOICE_MODEL)
        _voice = PiperVoice.load(_VOICE_MODEL)
    return _voice


def clean_for_speech(text: str) -> str:
    """Remove code blocks and markdown markers so TTS reads natural prose."""
    text = re.sub(r"```.*?```", " (código omitido) ", text, flags=re.DOTALL)
    text = re.sub(r"`[^`]*`", "", text)
    text = re.sub(r"[*_#>|]", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _synthesize_sync(text: str) -> Path:
    voice = _load_voice()
    wav_tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
    wav_tmp.close()
    wav_path = Path(wav_tmp.name)
    with wave.open(str(wav_path), "wb") as f:
        voice.synthesize_wav(text, f)

    ogg_path = wav_path.with_suffix(".ogg")
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(wav_path), "-c:a", "libopus", "-b:a", "32k",
         str(ogg_path)],
        capture_output=True,
        check=True,
    )
    wav_path.unlink(missing_ok=True)
    return ogg_path


async def synthesize(text: str) -> Path | None:
    """Returns path to an ogg/opus file, or None if text is unsuitable for TTS."""
    clean = clean_for_speech(text)
    if not clean or len(clean) > MAX_TTS_CHARS:
        return None
    async with _lock:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _synthesize_sync, clean)

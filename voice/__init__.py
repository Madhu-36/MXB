"""Voice subsystem for MXB: offline Speech-To-Text and Text-To-Speech."""

from __future__ import annotations

from voice.stt import transcribe_audio
from voice.tts import Speaker

__all__ = ["Speaker", "transcribe_audio"]

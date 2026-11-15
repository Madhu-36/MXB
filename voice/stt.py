"""Voice subsystem STT interface, delegating to the unified stt module."""

from __future__ import annotations

from pathlib import Path
import numpy as np

import stt


def transcribe(audio: np.ndarray, engine: str = "auto") -> str:
    """Delegate to root stt.transcribe."""
    return stt.transcribe(audio, engine=engine)


def prepare(audio: np.ndarray, target_peak: float = 0.90) -> np.ndarray:
    """Delegate to root stt.prepare."""
    return stt.prepare(audio, target_peak=target_peak)


def level(audio: np.ndarray) -> float:
    """Delegate to root stt.level."""
    return stt.level(audio)


def transcribe_audio(audio_path: str | Path, model_size: str | None = None) -> str:
    """Legacy helper for file path transcription."""
    import wave
    with wave.open(str(audio_path), "rb") as wf:
        n_frames = wf.getnframes()
        frames = wf.readframes(n_frames)
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    return stt.transcribe(samples)

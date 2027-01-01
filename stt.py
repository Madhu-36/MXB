"""Speech-to-Text (STT) module with offline faster-whisper and Google web speech fallback.

Handles Windows Smart App Control policy blocks gracefully by catching
[WinError 4551], writing full diagnostic tracebacks to data/stt_errors.log,
and falling back to Google Web Speech via SpeechRecognition.
"""

from __future__ import annotations

import datetime
import io
import sys
import tempfile
import threading
import traceback
import wave
from pathlib import Path
from typing import Any

import numpy as np

import config
from safety.logger import log_action

# Track whether we've already displayed the offline engine failure notice
_STT_LOCK = threading.Lock()
_OFFLINE_FAILURE_SHOWN: bool = False
_WHISPER_AVAILABLE: bool | None = None
_WHISPER_MODEL: Any = None


def reset_stt_state() -> None:
    """Reset cached offline whisper availability and notice flags."""
    global _OFFLINE_FAILURE_SHOWN, _WHISPER_AVAILABLE, _WHISPER_MODEL
    with _STT_LOCK:
        _OFFLINE_FAILURE_SHOWN = False
        _WHISPER_AVAILABLE = None
        _WHISPER_MODEL = None


def level(audio: np.ndarray) -> float:
    """Compute the Root Mean Square (RMS) energy level of an audio array.

    Args:
        audio: 1D numpy array of audio samples (float32 or int16).

    Returns:
        float: RMS level in range [0.0, 1.0].
    """
    if audio is None or len(audio) == 0:
        return 0.0

    samples = np.nan_to_num(np.asarray(audio, dtype=np.float32), nan=0.0, posinf=1.0, neginf=-1.0)
    # If integer samples were passed, scale to [-1.0, 1.0]
    if np.max(np.abs(samples)) > 1.5:
        samples = samples / 32768.0

    rms = np.sqrt(np.mean(np.square(samples)))
    return float(np.clip(rms, 0.0, 1.0))


def prepare(audio: np.ndarray, target_peak: float = 0.90) -> np.ndarray:
    """Normalize and condition microphone audio for speech recognition.

    Ensures mono 1D float32 output, scales low-amplitude microphone input,
    and prevents clipping.

    Args:
        audio: Input numpy array.
        target_peak: Target peak amplitude (default 0.90).

    Returns:
        Conditioned 1D float32 numpy array normalized to [-1.0, 1.0].
    """
    if audio is None or len(audio) == 0:
        return np.zeros(0, dtype=np.float32)

    safe_peak = float(np.clip(float(target_peak), 0.05, 1.0))
    data = np.nan_to_num(np.asarray(audio, dtype=np.float32), nan=0.0, posinf=1.0, neginf=-1.0).squeeze()
    if data.ndim > 1:
        data = np.mean(data, axis=1)

    # Scale int16 ranges if detected
    peak = np.max(np.abs(data))
    if peak > 1.5:
        data = data / 32768.0
        peak = np.max(np.abs(data))

    if peak > 1e-4:
        # Boost quiet microphone signals
        gain = safe_peak / peak
        # Limit excessive gain boost to avoid blowing up background noise
        gain = min(gain, 12.0)
        data = data * gain

    return np.clip(data, -1.0, 1.0).astype(np.float32)


def _log_stt_error_to_file(error_text: str) -> None:
    """Write detailed STT error tracebacks to data/stt_errors.log with lock and rotation."""
    from safety.logger import _rotate_if_oversized

    with _STT_LOCK:
        try:
            config.STT_ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_oversized(config.STT_ERROR_LOG)
            timestamp = datetime.datetime.now().isoformat()
            with open(config.STT_ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"=== {timestamp} ===\n{error_text}\n\n")
        except OSError as err:
            print(f"[STT Logger Error] Could not write to {config.STT_ERROR_LOG}: {err}")


def _transcribe_offline_whisper(audio: np.ndarray) -> str:
    """Attempt transcription using local faster-whisper model."""
    global _WHISPER_MODEL, _WHISPER_AVAILABLE
    from faster_whisper import WhisperModel

    with _STT_LOCK:
        if _WHISPER_MODEL is None:
            _WHISPER_MODEL = WhisperModel(
                config.WHISPER_MODEL_SIZE,
                device="cpu",
                compute_type=config.WHISPER_COMPUTE_TYPE,
            )
        model = _WHISPER_MODEL

    # Convert normalized float32 to temporary WAV for faster-whisper
    int16_data = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_name = tmp.name

    try:
        with wave.open(tmp_name, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(config.AUDIO_SAMPLE_RATE)
            wf.writeframes(int16_data.tobytes())

        segments, _ = model.transcribe(tmp_name, beam_size=5)
        text = " ".join(seg.text for seg in segments).strip()
        with _STT_LOCK:
            _WHISPER_AVAILABLE = True
        return text
    finally:
        if Path(tmp_name).exists():
            try:
                Path(tmp_name).unlink()
            except OSError:
                pass


def _transcribe_google_speech(audio: np.ndarray) -> str:
    """Transcribe audio using Google Web Speech API via SpeechRecognition."""
    import speech_recognition as sr

    # Convert float32 array [-1.0, 1.0] to 16-bit PCM bytes
    int16_data = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
    pcm_bytes = int16_data.tobytes()

    recognizer = sr.Recognizer()
    audio_data = sr.AudioData(
        frame_data=pcm_bytes,
        sample_rate=config.AUDIO_SAMPLE_RATE,
        sample_width=2,
    )

    try:
        # Use configured language (e.g. "en-US", "en-IN")
        text = recognizer.recognize_google(audio_data, language=config.STT_LANGUAGE)
        return text.strip()
    except sr.UnknownValueError:
        # Audio was unintelligible or silent
        return ""
    except sr.RequestError as exc:
        err_msg = f"Google Web Speech API request failed: {exc}"
        print(f"[Google STT Request Error] {err_msg}")
        _log_stt_error_to_file(err_msg)
        log_action("google_stt_request_error", {"error": str(exc)})
        return ""


def transcribe(audio: np.ndarray, engine: str = "auto") -> str:
    """Transcribe a mono float32 numpy audio buffer at 16000 Hz.

    Tries offline faster-whisper first. If blocked by Windows Smart App Control
    or otherwise unavailable, prints a single short line notice once per session,
    logs the full traceback to data/stt_errors.log, and falls back to
    Google Web Speech via SpeechRecognition.

    Args:
        audio: 1D numpy array of audio samples at 16000 Hz.
        engine: "auto" (default: try offline, then Google), "offline", or "google".

    Returns:
        Recognized speech string, or empty string if nothing understood.
    """
    global _OFFLINE_FAILURE_SHOWN, _WHISPER_AVAILABLE

    if audio is None or len(audio) == 0:
        return ""

    selected_engine = str(engine or "auto").strip().lower()
    if selected_engine not in ("auto", "offline", "google"):
        log_action("stt_invalid_engine", {"engine": selected_engine})
        return ""

    # Condition & normalize mic audio
    conditioned = prepare(audio)
    text = ""
    engine_used = ""

    # Strategy 1: Offline faster-whisper
    with _STT_LOCK:
        should_try_offline = selected_engine in ("auto", "offline") and _WHISPER_AVAILABLE is not False

    if should_try_offline:
        try:
            text = _transcribe_offline_whisper(conditioned)
            engine_used = "faster-whisper"
        except Exception as exc:
            tb_formatted = traceback.format_exc()
            _log_stt_error_to_file(tb_formatted)

            err_str = str(exc)
            reason = "WinError 4551" if ("4551" in err_str or "Application Control" in err_str) else (err_str or type(exc).__name__)
            with _STT_LOCK:
                _WHISPER_AVAILABLE = False
                show_notice = not _OFFLINE_FAILURE_SHOWN
                if show_notice:
                    _OFFLINE_FAILURE_SHOWN = True

            if show_notice:
                # Print exactly ONE short line once per session
                print(
                    f"[STT Notice] Offline Whisper unavailable ({reason}); using Google fallback. See data/stt_errors.log",
                    flush=True,
                )

            log_action("stt_offline_failed", {"error": str(exc)})

            if selected_engine == "offline":
                raise

    # Strategy 2: Fallback to Google Web Speech API
    if not text and selected_engine in ("auto", "google"):
        try:
            text = _transcribe_google_speech(conditioned)
            if text:
                engine_used = "google-speech"
        except Exception as exc:
            tb_formatted = traceback.format_exc()
            print(f"[STT Error] Google Web Speech fallback error: {exc}", flush=True)
            _log_stt_error_to_file(tb_formatted)
            log_action("stt_fallback_failed", {"error": str(exc)})

    # Print recognition result
    if text:
        print(f'You said: "{text}"', flush=True)
        log_action("transcribe_success", {"engine": engine_used, "text": text})
    else:
        print("Could not understand audio (or no speech detected).", flush=True)
        log_action("transcribe_empty", {"engine": engine})

    return text

"""Thread-safe, interruptible Text-To-Speech worker with pluggable backends."""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Protocol

import config
from safety.logger import log_action


class TTSBackend(Protocol):
    """Interface for pluggable TTS synthesis backends."""

    def speak(self, text: str) -> None: ...
    def stop(self) -> None: ...


class NullTTSBackend:
    """No-op backend used when audio hardware is unavailable or disabled."""

    def speak(self, text: str) -> None:
        return None

    def stop(self) -> None:
        return None


class SapiTTSBackend:
    """Windows SAPI5 TTS backend via pyttsx3 (local, zero cloud calls)."""

    def __init__(self, rate: int = config.TTS_RATE, volume: float = config.TTS_VOLUME, voice: str = "") -> None:
        import pyttsx3

        self._engine = pyttsx3.init()
        self._engine.setProperty("rate", max(80, min(400, int(rate))))
        self._engine.setProperty("volume", max(0.0, min(1.0, float(volume))))
        if voice:
            target = voice.strip().lower()
            try:
                for v in self._engine.getProperty("voices") or []:
                    v_name = getattr(v, "name", "") or ""
                    v_id = getattr(v, "id", "") or ""
                    if target in v_name.lower() or target in v_id.lower():
                        self._engine.setProperty("voice", v.id)
                        break
            except Exception:
                pass

    def speak(self, text: str) -> None:
        self._engine.say(text)
        self._engine.runAndWait()

    def stop(self) -> None:
        try:
            self._engine.stop()
        except Exception:
            pass


def create_tts_backend(
    engine_name: str | None = None,
    rate: int = config.TTS_RATE,
    volume: float = config.TTS_VOLUME,
    voice: str | None = None,
) -> TTSBackend:
    """Factory creating the configured local TTS backend cleanly."""
    selected = (engine_name or config.TTS_ENGINE or "sapi").strip().lower()
    selected_voice = config.TTS_VOICE if voice is None else voice
    if selected == "null":
        return NullTTSBackend()
    if selected in ("sapi", "pyttsx3", "auto"):
        return SapiTTSBackend(rate=rate, volume=volume, voice=selected_voice)
    raise ValueError(f"Unsupported TTS engine: '{selected}'")


class Speaker:
    """Manages speech synthesis in a dedicated background worker thread."""

    def __init__(
        self,
        rate: int = config.TTS_RATE,
        volume: float = config.TTS_VOLUME,
        voice: str | None = None,
        engine_name: str | None = None,
        backend: TTSBackend | None = None,
    ) -> None:
        self.rate = max(80, min(400, int(rate)))
        self.volume = max(0.0, min(1.0, float(volume)))
        self.voice = config.TTS_VOICE if voice is None else voice
        self.engine_name = (engine_name or config.TTS_ENGINE or "sapi").lower()
        self._injected_backend = backend
        self._backend: TTSBackend | None = backend
        self._engine: Any | None = getattr(backend, "_engine", None)
        self._queue: list[str] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._is_speaking = False
        self._thread = threading.Thread(target=self._worker, daemon=True, name="MXB-Speaker")
        self._thread.start()

    @property
    def is_speaking(self) -> bool:
        """Returns True if the speaker is currently outputting voice."""
        return self._is_speaking

    def say(self, text: str) -> None:
        """Enqueue text for speech playback, formatting phonetic abbreviations."""
        if getattr(config, "SILENT_MODE", False):
            return
        clean = text.strip()
        if not clean:
            return
        spoken = config.format_for_speech(clean)
        with self._lock:
            self._queue.append(spoken)

    def stop(self) -> None:
        """Interrupt and clear any pending or in-progress speech."""
        self._stop_event.set()
        with self._lock:
            self._queue.clear()
        if self._backend is not None:
            try:
                self._backend.stop()
            except Exception:
                pass
        if self._engine is not None:
            try:
                self._engine.stop()
            except Exception:
                pass

    def _worker(self) -> None:
        """Background loop reading from queue and synthesizing audio."""
        if self._backend is None:
            try:
                self._backend = create_tts_backend(
                    engine_name=self.engine_name,
                    rate=self.rate,
                    volume=self.volume,
                    voice=self.voice,
                )
                self._engine = getattr(self._backend, "_engine", None)
            except Exception as exc:
                log_action("tts_init_failed", {"error": str(exc), "engine": self.engine_name})
                return

        while True:
            text: str | None = None
            with self._lock:
                if self._queue:
                    text = self._queue.pop(0)

            if text is None:
                time.sleep(0.05)
                continue

            if self._stop_event.is_set():
                self._stop_event.clear()
                continue

            self._is_speaking = True
            try:
                log_action("speak", {"text": text, "engine": self.engine_name})
                self._backend.speak(text)
            except Exception as exc:
                log_action("tts_playback_error", {"error": str(exc), "text": text})
            finally:
                self._is_speaking = False

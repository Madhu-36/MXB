"""Thread-safe, interruptible Text-To-Speech worker using pyttsx3."""

from __future__ import annotations

import threading
import time
from typing import Any

from config import TTS_RATE, TTS_VOLUME
from safety.logger import log_action


class Speaker:
    """Manages speech synthesis in a dedicated background worker thread."""

    def __init__(self, rate: int = TTS_RATE, volume: float = TTS_VOLUME) -> None:
        self.rate = rate
        self.volume = volume
        self._queue: list[str] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._is_speaking = False
        self._engine: Any | None = None
        self._thread = threading.Thread(target=self._worker, daemon=True, name="MXB-Speaker")
        self._thread.start()

    @property
    def is_speaking(self) -> bool:
        """Returns True if the speaker is currently outputting voice."""
        return self._is_speaking

    def say(self, text: str) -> None:
        """Enqueue text for speech playback, formatting phonetic abbreviations."""
        import config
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
        if self._engine is not None:
            try:
                self._engine.stop()
            except Exception:
                pass

    def _worker(self) -> None:
        """Background loop reading from queue and synthesizing audio."""
        try:
            import pyttsx3  # lazy import inside worker thread for COM compatibility
            engine = pyttsx3.init()
            engine.setProperty("rate", self.rate)
            engine.setProperty("volume", self.volume)
            self._engine = engine
        except Exception as exc:
            log_action("tts_init_failed", {"error": str(exc)})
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
                log_action("speak", {"text": text})
                engine.say(text)
                engine.runAndWait()
            except Exception as exc:
                log_action("tts_playback_error", {"error": str(exc), "text": text})
            finally:
                self._is_speaking = False

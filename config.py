"""Configuration module for MXB (Machine eXecutive Brain).

Contains all project-wide constants, path definitions, audio parameters,
whitelists, LLM planner settings, and runtime configurations.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Directories and Paths
# ---------------------------------------------------------------------------

PROJECT_DIR: Path = Path(__file__).resolve().parent
DATA_DIR: Path = PROJECT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

PROMPTS_DIR: Path = PROJECT_DIR / "prompts"
PROMPTS_DIR.mkdir(parents=True, exist_ok=True)

MEMORY_FILE: Path = DATA_DIR / "memory.json"
REMINDERS_FILE: Path = DATA_DIR / "reminders.json"
LOG_FILE: Path = DATA_DIR / "action_log.jsonl"
ACTIONS_LOG: Path = DATA_DIR / "actions.log"
STT_ERROR_LOG: Path = DATA_DIR / "stt_errors.log"

# Default save folder for user-generated documents/notes (configurable)
DEFAULT_SAVE_DIR: Path = Path(os.environ.get("MXB_SAVE_DIR", Path.home() / "Documents"))

# Allowed root paths for file operations (path security boundary)
ALLOWED_ROOTS: list[Path] = [
    Path.home() / "Documents",
    Path.home() / "Desktop",
    Path.home() / "Downloads",
    Path.home() / "Pictures",
    PROJECT_DIR,
]

# ---------------------------------------------------------------------------
# Voice & Audio Settings
# ---------------------------------------------------------------------------

def parse_input_device(raw: int | str | None) -> int | str | None:
    """Validate and normalize INPUT_DEVICE (None, non-negative int index, or device name)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("INPUT_DEVICE cannot be a boolean.")
    if isinstance(raw, int):
        if raw < 0:
            raise ValueError("INPUT_DEVICE index cannot be negative.")
        return raw
    text = str(raw).strip()
    if not text:
        return None
    if text.lstrip("+-").isdigit():
        idx = int(text)
        if idx < 0:
            raise ValueError("INPUT_DEVICE index cannot be negative.")
        return idx
    return text


def _safe_env_input_device() -> int | str | None:
    raw = os.environ.get("MXB_INPUT_DEVICE")
    try:
        return parse_input_device(raw)
    except ValueError:
        return None


# Audio input device index or name (None = system default microphone)
INPUT_DEVICE: int | str | None = _safe_env_input_device()

# STT Engine: "auto" (faster-whisper with Google fallback), "offline", or "google"
STT_ENGINE: str = os.environ.get("MXB_STT_ENGINE", "auto")

# Language for speech recognition (e.g. "en-US", "en-IN")
STT_LANGUAGE: str = os.environ.get("MXB_STT_LANGUAGE", "en-US")

# Push-to-talk sampling rate & buffering
AUDIO_SAMPLE_RATE: int = 16000
AUDIO_CHANNELS: int = 1
AUDIO_DTYPE: str = "float32"
PRE_BUFFER_SECONDS: float = 0.4
POST_BUFFER_SECONDS: float = 0.4
MIN_UTTERANCE_SECONDS: float = 0.5

# Offline STT model configuration (faster-whisper)
WHISPER_MODEL_SIZE: str = os.environ.get("MXB_WHISPER_MODEL", "base")
WHISPER_COMPUTE_TYPE: str = os.environ.get("MXB_WHISPER_COMPUTE", "int8")

# TTS settings (pluggable backend, Windows SAPI default)
TTS_ENGINE: str = os.environ.get("MXB_TTS_ENGINE", "sapi").lower()
TTS_VOICE: str = os.environ.get("MXB_TTS_VOICE", "")
TTS_RATE: int = 170
TTS_VOLUME: float = 1.0
TTS_STOP_KEY: str = "f10"
SILENT_MODE: bool = False

# ---------------------------------------------------------------------------
# Persona & Identity Settings (JARVIS-Style)
# ---------------------------------------------------------------------------

ASSISTANT_NAME: str = os.environ.get("MXB_ASSISTANT_NAME", "MXB")
USER_NAME: str = os.environ.get("MXB_USER_NAME", "Madhu")
ADDRESS_TERM: str = os.environ.get("MXB_ADDRESS_TERM", "M")
ADDRESS_TERM_SPOKEN: str = os.environ.get("MXB_ADDRESS_TERM_SPOKEN", "Em")

# Phonetic variants speech recognition may produce for user's name
USER_NAME_VARIANTS: set[str] = {
    "madhu",
    "madu",
    "mad do",
    "matt due",
    "maadhu",
}

# Common colloquial phrases following 'call me' that must never be treated as names
DISALLOWED_NAME_PHRASES: set[str] = {
    "back",
    "later",
    "a cab",
    "when you can",
    "an ambulance",
    "a taxi",
    "a ride",
    "an uber",
    "tomorrow",
    "tonight",
    "soon",
    "sometime",
    "asap",
    "right now",
    "at 5",
    "crazy",
    "stupid",
    "maybe",
    "names",
    "again",
    "on my phone",
    "up",
    "what you want",
    "if you want",
}


def is_valid_name_phrase(candidate: str) -> bool:
    """Validate that candidate address term is 1-2 words and not a disallowed colloquial phrase."""
    import re

    clean = candidate.strip().strip(".'\"")
    if not clean:
        return False

    words = clean.split()
    if not (1 <= len(words) <= 2):
        return False

    lower = clean.lower()
    if lower in DISALLOWED_NAME_PHRASES:
        return False

    for disallowed in DISALLOWED_NAME_PHRASES:
        if lower == disallowed or lower.startswith(disallowed + " "):
            return False

    # Ensure words contain standard name characters (letters, hyphens, apostrophes)
    for w in words:
        if not re.match(r"^[A-Za-z\-']+$", w):
            return False

    return True


def format_for_speech(text: str, address_term: str | None = None, spoken_term: str | None = None) -> str:
    """Format text for speech synthesis so abbreviation 'M' is pronounced 'Em'
    ONLY when used as a name (greeting, sentence start, or after a comma),
    and NEVER for measurements or numbers (e.g. '5 M', '100 M', '50 M / s').
    """
    if not text:
        return text

    import re

    term = address_term or ADDRESS_TERM
    spoken = spoken_term or ADDRESS_TERM_SPOKEN

    if not term:
        return text

    # When term is single letter 'M', only transform when used as a name
    if len(term) == 1:
        esc = re.escape(term)
        # Disallow units like "/ s" or hyphens or colons right after term
        end_boundary = r"(?=[,.!?\s]|$)(?!\s*/\s*[A-Za-z])(?![:\-])"
        # Pattern 1: Preceded by comma: ", M" (and NOT preceded by digits)
        text = re.sub(
            rf"(?<!\d)(?<!\d\s),\s*{esc}\b{end_boundary}",
            f", {spoken}",
            text,
        )
        # Pattern 2: Start of sentence or string: "(^|[.!?]\s+)M"
        text = re.sub(
            rf"(^|(?<=[.!?]\s)){esc}\b{end_boundary}",
            lambda m: f"{m.group(1)}{spoken}",
            text,
        )
        # Pattern 3: Following greetings, farewells, or calling phrases without a comma
        text = re.sub(
            rf"\b(hello|hi|hey|good\s+morning|good\s+afternoon|good\s+evening|good\s+night|"
            rf"morning|bye|goodbye|welcome(?:\s+back)?|greetings|thanks|thank\s+you|"
            rf"okay|ok|sorry|call\s+you|address\s+you\s+as|call\s+me|address\s+me\s+as)"
            rf"\s+{esc}\b{end_boundary}",
            rf"\1 {spoken}",
            text,
            flags=re.IGNORECASE,
        )
        return text

    # For multi-character names (e.g. 'Madhu', 'Sam'), replace word boundary if not preceded by digits
    pattern = rf"(?<!\d)(?<!\d\s)\b{re.escape(term)}\b"
    return re.sub(pattern, spoken, text)

# ---------------------------------------------------------------------------
# Conversation Window (Follow-Up Mode)
# ---------------------------------------------------------------------------

# Seconds to keep listening for follow-ups without pressing F9
CONVERSATION_WINDOW: float = float(os.environ.get("MXB_CONVERSATION_WINDOW", "8.0"))

# Phrases that immediately end the active conversation window
CONVERSATION_EXIT_PHRASES: set[str] = {
    "that's all",
    "that is all",
    "thats all",
    "nothing else",
    "never mind",
    "nevermind",
    "cancel",
    "goodbye",
    "bye",
    "stop listening",
}

# ---------------------------------------------------------------------------
# HUD (Heads-Up Display) Settings (Tkinter, Pure Python)
# ---------------------------------------------------------------------------

HUD_ENABLED: bool = os.environ.get("MXB_HUD", "1").lower() in ("1", "true", "yes")
HUD_HOTKEY: str = "f8"
HUD_ALPHA: float = float(os.environ.get("MXB_HUD_ALPHA", "0.90"))
HUD_WIDTH: int = 360
HUD_HEIGHT: int = 440

# ---------------------------------------------------------------------------
# Proactive Companion Settings (All Easy to Toggle / Opt-In)
# ---------------------------------------------------------------------------

PROACTIVE_BRIEFING_ENABLED: bool = os.environ.get("MXB_PROACTIVE_BRIEFING", "1").lower() in ("1", "true", "yes")
PROACTIVE_HABITS_ENABLED: bool = os.environ.get("MXB_PROACTIVE_HABITS", "0").lower() in ("1", "true", "yes")
WEATHER_ENABLED: bool = os.environ.get("MXB_WEATHER_ENABLED", "0").lower() in ("1", "true", "yes")
WEATHER_LATITUDE: float = float(os.environ.get("MXB_WEATHER_LAT", "12.9716"))
WEATHER_LONGITUDE: float = float(os.environ.get("MXB_WEATHER_LON", "77.5946"))
QUIET_HOURS_START: int = int(os.environ.get("MXB_QUIET_START", "22"))   # 22:00 (10 PM)
QUIET_HOURS_END: int = int(os.environ.get("MXB_QUIET_END", "7"))        # 07:00 (7 AM)
QUIET_HOURS_ENABLED: bool = os.environ.get("MXB_QUIET_HOURS", "1").lower() in ("1", "true", "yes")


def is_quiet_hours(now=None) -> bool:
    """Return True if current local hour falls inside the configured quiet window."""
    if not QUIET_HOURS_ENABLED:
        return False
    import datetime

    current = now or datetime.datetime.now()
    hour = current.hour
    start = QUIET_HOURS_START % 24
    end = QUIET_HOURS_END % 24
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end

# ---------------------------------------------------------------------------
# Hotkeys & Controls
# ---------------------------------------------------------------------------

PUSH_TO_TALK_KEY: str = "f9"
KILL_SWITCH_KEY: str = "esc"

# ---------------------------------------------------------------------------
# LLM Planner Settings
# ---------------------------------------------------------------------------

# Provider: "anthropic" | "ollama" | "openai_compatible" | "mock"
LLM_PROVIDER: str = os.environ.get("MXB_LLM_PROVIDER", "anthropic").lower()

# Model identifier
LLM_MODEL: str = os.environ.get(
    "MXB_LLM_MODEL",
    "claude-3-5-haiku-20241022" if LLM_PROVIDER == "anthropic" else "llama3.2",
)

# Base URL override (used for Ollama or custom OpenAI-compatible endpoints)
LLM_BASE_URL: str = os.environ.get(
    "MXB_LLM_BASE_URL",
    "http://localhost:11434" if LLM_PROVIDER == "ollama" else "https://api.anthropic.com/v1/messages",
)

LLM_TIMEOUT: float = float(os.environ.get("MXB_LLM_TIMEOUT", "30.0"))
LLM_MAX_TOKENS: int = int(os.environ.get("MXB_LLM_MAX_TOKENS", "1024"))

# API Key: strictly read from Windows environment variable MXB_API_KEY
# Never hardcoded or logged to avoid cloud sync leaks
def get_api_key() -> str:
    """Retrieve API key from environment variable MXB_API_KEY."""
    return os.environ.get("MXB_API_KEY", "").strip()

# ---------------------------------------------------------------------------
# Safety & App Whitelist
# ---------------------------------------------------------------------------

# Baseline built-in applications. Unknown apps will trigger dynamic approval prompt.
APP_WHITELIST: set[str] = {
    "notepad",
    "calculator",
    "calc",
    "explorer",
    "file explorer",
    "mspaint",
    "paint",
    "wordpad",
    "snipping tool",
    "snippingtool",
    "task manager",
    "taskmgr",
    "control panel",
    "control",
    "msedge",
    "edge",
}

# Known executable mapping
APP_ALIASES: dict[str, str] = {
    "calculator": "calc",
    "paint": "mspaint",
    "file explorer": "explorer",
    "files": "explorer",
    "task manager": "taskmgr",
    "control panel": "control",
    "snipping tool": "snippingtool",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
}

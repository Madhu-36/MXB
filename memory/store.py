"""JSON-backed persistent memory store for MXB."""

from __future__ import annotations

import copy
import datetime
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

import config
from config import MEMORY_FILE
from safety.logger import log_action

MAX_FACTS_COUNT = 100
MAX_CORRECTIONS_COUNT = 100
MAX_MACROS_COUNT = 50

_SECRET_KEY_PATTERN = re.compile(
    r"\b(?:password|passcode|passphrase|secret|api[_ ]?key|token|private[_ ]?key|pin\s+code|cvv|credit\s*card)\b",
    re.IGNORECASE,
)
_SECRET_VALUE_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def is_sensitive_secret(key: str = "", value: str = "") -> bool:
    """Return True if key or value appears to contain a secret, password, or API key."""
    combined_text = f"{key} {value}".strip()
    if not combined_text:
        return False
    if key and _SECRET_KEY_PATTERN.search(key):
        return True
    if value and _SECRET_KEY_PATTERN.search(value):
        return True
    for pat in _SECRET_VALUE_PATTERNS:
        if pat.search(combined_text):
            return True
    active_key = config.get_api_key()
    if active_key and len(active_key) >= 6 and active_key in combined_text:
        return True
    return False


class Memory:
    """Manages persistent key-value configuration, custom whitelists, and learning state."""

    def __init__(self, filepath: Path | None = None) -> None:
        self.filepath: Path = filepath or MEMORY_FILE
        self._lock = threading.Lock()
        self.data: dict[str, Any] = {
            "user_name": config.USER_NAME,
            "address_term": config.ADDRESS_TERM,
            "address_term_spoken": config.ADDRESS_TERM_SPOKEN,
            "corrections": {},
            "favourite_folders": {},
            "app_aliases": {},
            "app_whitelist": [],
            "facts": {},
            "macros": {},
            "suggested_habits": [],
            "declined_habits": [],
            "habit_suggestions_muted": False,
        }
        self.load()

    def load(self) -> dict[str, Any]:
        """Load memory contents from disk."""
        with self._lock:
            if self.filepath.exists():
                try:
                    with open(self.filepath, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                        if isinstance(loaded, dict):
                            self.data["user_name"] = loaded.get("user_name", config.USER_NAME)
                            self.data["address_term"] = loaded.get("address_term", config.ADDRESS_TERM)
                            self.data["address_term_spoken"] = loaded.get("address_term_spoken", config.ADDRESS_TERM_SPOKEN)
                            self.data["corrections"] = loaded.get("corrections", {})
                            self.data["favourite_folders"] = loaded.get("favourite_folders", {})
                            self.data["app_aliases"] = loaded.get("app_aliases", {})
                            self.data["app_whitelist"] = loaded.get("app_whitelist", [])
                            self.data["facts"] = loaded.get("facts", {})
                            self.data["macros"] = loaded.get("macros", {})
                            self.data["suggested_habits"] = loaded.get("suggested_habits", [])
                            self.data["declined_habits"] = loaded.get("declined_habits", [])
                            self.data["habit_suggestions_muted"] = bool(loaded.get("habit_suggestions_muted", False))

                            # Keep runtime config in sync with persisted values
                            config.USER_NAME = self.data["user_name"]
                            config.ADDRESS_TERM = self.data["address_term"]
                            config.ADDRESS_TERM_SPOKEN = self.data["address_term_spoken"]
                except (json.JSONDecodeError, OSError) as exc:
                    log_action("memory_load_error", {"error": str(exc)})
            return self.data

    def save(self) -> None:
        """Persist current memory state atomically to disk."""
        with self._lock:
            self.filepath.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.filepath.with_name(f".{self.filepath.name}.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.filepath)
            log_action("memory_saved", {"path": str(self.filepath)})

    # App Whitelist (Dynamic) -----------------------------------------------

    def get_app_whitelist(self) -> list[str]:
        """Retrieve custom approved applications list."""
        with self._lock:
            return list(self.data.get("app_whitelist", []))

    def add_to_app_whitelist(self, app_name: str) -> None:
        """Add an application to the approved whitelist and save."""
        clean = app_name.strip().lower()
        with self._lock:
            whitelist = self.data.setdefault("app_whitelist", [])
            if clean not in whitelist:
                whitelist.append(clean)
        self.save()
        log_action("app_whitelist_added", {"app": clean})

    def is_app_whitelisted(self, app_name: str) -> bool:
        """Check if an app name is stored in the persistent approved list."""
        clean = app_name.strip().lower()
        with self._lock:
            return clean in self.data.get("app_whitelist", [])

    # App Aliases -----------------------------------------------------------

    def get_app_alias(self, name: str) -> str | None:
        """Retrieve registered executable alias for an app name."""
        with self._lock:
            return self.data["app_aliases"].get(name.lower())

    def set_app_alias(self, name: str, target: str) -> None:
        """Register or update an app alias."""
        with self._lock:
            self.data["app_aliases"][name.lower()] = target
        self.save()

    # Favourite Folders -----------------------------------------------------

    def get_favourite_folder(self, label: str) -> str | None:
        """Retrieve path mapped to a friendly folder label."""
        with self._lock:
            return self.data["favourite_folders"].get(label.lower())

    def set_favourite_folder(self, label: str, path_str: str) -> None:
        """Store a folder alias."""
        with self._lock:
            self.data["favourite_folders"][label.lower()] = path_str
        self.save()

    # Corrections -----------------------------------------------------------

    def get_correction(self, phrase: str) -> str | None:
        """Retrieve known correction for a misheard or ambiguous phrase."""
        with self._lock:
            return self.data["corrections"].get(phrase.lower())

    def set_correction(self, phrase: str, corrected: str) -> None:
        """Save a user correction (blocking secrets and capping dictionary size)."""
        if is_sensitive_secret(phrase, corrected):
            raise ValueError("Cannot store secrets, passwords, or API keys in memory.")
        with self._lock:
            corrs = self.data.setdefault("corrections", {})
            corrs[phrase.lower()] = corrected
            while len(corrs) > MAX_CORRECTIONS_COUNT:
                oldest = next(iter(corrs))
                del corrs[oldest]
        self.save()

    # Facts & Preferences ---------------------------------------------------

    def set_fact(self, key: str, value: str) -> None:
        """Store a non-sensitive fact or preference, capping storage size."""
        if is_sensitive_secret(key, value):
            raise ValueError("Cannot store secrets, passwords, or API keys in memory.")
        clean_key = key.strip().lower()
        clean_val = value.strip()
        with self._lock:
            facts = self.data.setdefault("facts", {})
            if clean_key in facts:
                del facts[clean_key]
            facts[clean_key] = clean_val
            while len(facts) > MAX_FACTS_COUNT:
                oldest = next(iter(facts))
                del facts[oldest]
        self.save()

    def get_fact(self, key: str) -> str | None:
        """Retrieve a stored fact by key."""
        with self._lock:
            return self.data.get("facts", {}).get(key.strip().lower())

    # Macros ----------------------------------------------------------------

    def get_macro(self, name: str) -> list[dict[str, Any]] | None:
        """Retrieve a deep copy of saved macro steps by name."""
        clean = name.strip().lower()
        with self._lock:
            steps = self.data.get("macros", {}).get(clean)
            return copy.deepcopy(steps) if isinstance(steps, list) else None

    def save_macro(self, name: str, steps: list[dict[str, Any]]) -> None:
        """Persist a macro under lock, blocking secrets and capping count."""
        clean = name.strip().lower()
        if not clean or not isinstance(steps, list) or not steps:
            raise ValueError("Macro name and non-empty steps are required.")
        if is_sensitive_secret(clean, json.dumps(steps, default=str)):
            raise ValueError("Cannot store secrets, passwords, or API keys in memory.")
        with self._lock:
            macros = self.data.setdefault("macros", {})
            if clean in macros:
                del macros[clean]
            macros[clean] = copy.deepcopy(steps)
            while len(macros) > MAX_MACROS_COUNT:
                oldest = next(iter(macros))
                del macros[oldest]
        self.save()
        log_action("macro_saved", {"macro": clean, "steps": len(steps)})

    # User Identity & Address Terms -----------------------------------------

    def get_address_term(self) -> str:
        """Get term MXB calls the user (defaults to 'M')."""
        with self._lock:
            return self.data.get("address_term", config.ADDRESS_TERM)

    def set_address_term(self, term: str, spoken: str | None = None) -> None:
        """Update address term and phonetic spoken pronunciation, saving to disk."""
        clean = term.strip()
        clean_spoken = (
            spoken.strip()
            if isinstance(spoken, str) and spoken.strip()
            else ("Em" if clean.upper() == "M" else clean)
        )
        with self._lock:
            self.data["address_term"] = clean
            config.ADDRESS_TERM = clean
            self.data["address_term_spoken"] = clean_spoken
            config.ADDRESS_TERM_SPOKEN = clean_spoken
        self.save()
        log_action("address_term_updated", {"address_term": clean, "spoken": clean_spoken})
        try:
            from core.planner import invalidate_planner_prompt_cache
            invalidate_planner_prompt_cache()
        except ImportError:
            pass

    def get_user_name(self) -> str:
        """Get user's full name (defaults to 'Madhu')."""
        with self._lock:
            return self.data.get("user_name", config.USER_NAME)

    def set_user_name(self, name: str) -> None:
        """Update user's full name, saving to disk."""
        clean = name.strip()
        with self._lock:
            self.data["user_name"] = clean
            config.USER_NAME = clean
        self.save()
        log_action("user_name_updated", {"user_name": clean})
        try:
            from core.planner import invalidate_planner_prompt_cache
            invalidate_planner_prompt_cache()
        except ImportError:
            pass

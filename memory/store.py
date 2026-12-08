"""JSON-backed persistent memory store for MXB."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import config
from config import MEMORY_FILE
from safety.logger import log_action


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
        """Save a user correction."""
        with self._lock:
            self.data["corrections"][phrase.lower()] = corrected
        self.save()

    # User Identity & Address Terms -----------------------------------------

    def get_address_term(self) -> str:
        """Get term MXB calls the user (defaults to 'M')."""
        with self._lock:
            return self.data.get("address_term", config.ADDRESS_TERM)

    def set_address_term(self, term: str, spoken: str | None = None) -> None:
        """Update address term and phonetic spoken pronunciation, saving to disk."""
        clean = term.strip()
        with self._lock:
            self.data["address_term"] = clean
            config.ADDRESS_TERM = clean
            if spoken:
                self.data["address_term_spoken"] = spoken.strip()
                config.ADDRESS_TERM_SPOKEN = spoken.strip()
        self.save()
        log_action("address_term_updated", {"address_term": clean, "spoken": spoken})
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

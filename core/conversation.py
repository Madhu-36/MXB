"""Conversation manager for follow-up windows, countdowns, and referent resolution."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

import config
from hud.controller import HUDController
from hud.state import HUDState


def is_conversation_exit_phrase(text: str) -> bool:
    """Determine if user input signifies the conclusion of an active conversation."""
    clean = re.sub(r"[^\w\s]", "", text.strip().lower())
    clean = re.sub(r"\s+", " ", clean)

    if not clean:
        return False

    for phrase in config.CONVERSATION_EXIT_PHRASES:
        norm_phrase = re.sub(r"[^\w\s]", "", phrase.lower())
        pattern = r"\b" + re.escape(norm_phrase) + r"\b"
        if re.search(pattern, clean):
            return True

    return False


@dataclass
class ConversationSession:
    """Manages the interactive follow-up window after MXB delivers a response."""

    window_duration: float = config.CONVERSATION_WINDOW
    active: bool = False
    window_end_time: float = 0.0
    hud: HUDController | None = None

    def start(self, duration: float | None = None) -> None:
        """Open or refresh the follow-up conversation window."""
        self.window_duration = duration or config.CONVERSATION_WINDOW
        self.window_end_time = time.time() + self.window_duration
        self.active = True

        if self.hud:
            self.hud.set_state(HUDState.FOLLOW_UP)
            self.hud.set_countdown(self.window_duration)

    def tick(self) -> float:
        """Update and return the remaining countdown seconds.
        If expired, automatically transitions session to inactive.
        """
        if not self.active:
            return 0.0

        remaining = max(0.0, self.window_end_time - time.time())
        if self.hud:
            self.hud.set_countdown(remaining)

        if remaining <= 0.0:
            self.close()
            return 0.0

        return remaining

    def close(self) -> None:
        """Close the follow-up window and return to IDLE state."""
        self.active = False
        self.window_end_time = 0.0
        if self.hud:
            self.hud.set_countdown(0.0)
            if self.hud.snapshot.state == HUDState.FOLLOW_UP:
                self.hud.set_state(HUDState.IDLE)


def _format_duration_label(amount: Any, unit: str) -> str:
    """Format duration cleanly without pluralizing singular units or doubling 's'."""
    base_unit = str(unit or "minute").strip().lower().rstrip("s") or "minute"
    try:
        is_singular = float(amount) == 1.0
    except (TypeError, ValueError):
        is_singular = False
    suffix = base_unit if is_singular else f"{base_unit}s"
    return f"{amount} {suffix}"


def extract_referents_from_actions(recent_actions: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract explicit entity targets from recent actions to aid pronoun and follow-up resolution.

    Identifies:
      - 'last_file': Most recent file written, read, or modified.
      - 'last_app': Most recent application opened, focused, or typed into.
      - 'last_text': Most recent text written, typed, or copied.
      - 'last_duration': Most recent timer or reminder duration.
      - 'last_url': Most recent web URL opened.
      - 'last_folder': Most recent directory listed.
      - 'last_timer_label': Most recent timer or reminder label.
      - 'last_window': Most recent window title focused.
    """
    referents: dict[str, Any] = {}
    if not recent_actions:
        return referents

    for act in reversed(recent_actions):
        if not isinstance(act, dict):
            continue
        args = act.get("args") or {}
        if not isinstance(args, dict):
            continue

        # File targets
        if not referents.get("last_file"):
            if "filepath" in args:
                referents["last_file"] = args["filepath"]
            elif "target_path" in args:
                referents["last_file"] = args["target_path"]
            elif "source_path" in args:
                referents["last_file"] = args["source_path"]

        # Application targets
        if not referents.get("last_app"):
            if "app_name" in args:
                referents["last_app"] = args["app_name"]
            elif "expected_app" in args:
                referents["last_app"] = args["expected_app"]

        # Window targets
        if not referents.get("last_window") and "window_title" in args:
            referents["last_window"] = args["window_title"]

        # Text/Content targets
        if not referents.get("last_text"):
            if "content" in args:
                referents["last_text"] = args["content"]
            elif "text" in args:
                referents["last_text"] = args["text"]

        # URL / folder / timer label targets
        if not referents.get("last_url") and "url" in args:
            referents["last_url"] = args["url"]

        if not referents.get("last_folder") and "dirpath" in args and str(args["dirpath"]).strip():
            referents["last_folder"] = args["dirpath"]

        if not referents.get("last_timer_label"):
            if "label" in args and str(args["label"]).strip():
                referents["last_timer_label"] = args["label"]
            elif "message" in args and act.get("tool") in ("set_timer", "set_reminder") and str(args["message"]).strip():
                referents["last_timer_label"] = args["message"]

        # Duration/Time targets
        if not referents.get("last_duration"):
            if "seconds" in args:
                referents["last_duration"] = _format_duration_label(args["seconds"], "second")
            elif "minutes" in args:
                referents["last_duration"] = _format_duration_label(args["minutes"], "minute")
            elif "duration" in args:
                unit = args.get("unit", "minute")
                referents["last_duration"] = _format_duration_label(args["duration"], unit)

    return referents

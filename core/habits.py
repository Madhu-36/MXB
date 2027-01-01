"""Habit pattern detector for proactive opt-in macro suggestions.

Detects when the user repeats the same 3 actions around the same time of day
across 3 or more distinct days and prepares a one-time suggestion.
"""

from __future__ import annotations

import collections
from contextlib import nullcontext
import datetime
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config
from memory.store import Memory

_IGNORED_LOG_ACTIONS = {
    "startup",
    "session_start",
    "memory_saved",
    "memory_load_error",
    "process_input",
    "route_match",
    "route_unmatched",
    "applied_correction",
    "transcribe_success",
    "transcribe_empty",
    "stt_offline_failed",
    "speak",
    "plan_execution",
    "planner_plan_generated",
    "planner_replan_generated",
    "kill_switch_pressed",
}


@dataclass
class HabitSuggestion:
    """Candidate recurring workflow detected from user history."""

    signature: str
    actions: tuple[str, str, str]
    target_hour: int
    days_count: int
    prompt: str


def _parse_action_label(entry: dict[str, Any]) -> str | None:
    action = str(entry.get("action", "")).strip()
    if not action or action in _IGNORED_LOG_ACTIONS:
        return None
    details = entry.get("details") or {}
    if action == "open_app" and details.get("app"):
        return f"open_app:{str(details['app']).lower()}"
    if action == "web_search" and details.get("query"):
        return "web_search"
    if action in ("write_file", "write_note"):
        return "write_file"
    if action == "open_url" and details.get("url"):
        return f"open_url:{details['url']}"
    return action


def detect_recurring_habit(
    memory: Memory,
    log_file: Path | None = None,
    min_days: int = 3,
    sequence_len: int = 3,
    hour_tolerance: int = 1,
    max_log_lines: int = 5000,
) -> HabitSuggestion | None:
    """Inspect recent historical actions and return at most ONE unsuggested recurring 3-step habit.

    Returns None if habit suggestions are globally muted ('don't ask again'),
    or if no pattern meets threshold across >= min_days distinct dates.
    """
    if memory.data.get("habit_suggestions_muted"):
        return None
    if min_days < 1 or sequence_len < 1 or hour_tolerance < 0:
        return None

    target_log = log_file or config.LOG_FILE
    if not target_log.exists():
        return None

    per_day_events: dict[str, list[tuple[int, str]]] = {}
    try:
        with open(target_log, "r", encoding="utf-8", errors="replace") as f:
            recent_lines = collections.deque(f, maxlen=max(100, int(max_log_lines)))
        for line in recent_lines:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if not isinstance(entry, dict):
                    continue
                ts_raw = entry.get("timestamp")
                label = _parse_action_label(entry)
                if not ts_raw or not label:
                    continue
                dt = datetime.datetime.fromisoformat(str(ts_raw))
                day_key = dt.date().isoformat()
                per_day_events.setdefault(day_key, []).append((dt.hour, label))
            except (ValueError, json.JSONDecodeError, TypeError):
                continue
    except OSError:
        return None

    # Map sequence -> list of (day_key, start_hour)
    occurrences: dict[tuple[str, ...], list[tuple[str, int]]] = {}
    for day_key, events in per_day_events.items():
        if len(events) < sequence_len:
            continue
        seen_today: set[tuple[str, ...]] = set()
        for i in range(len(events) - sequence_len + 1):
            window = events[i : i + sequence_len]
            seq = tuple(lbl for _, lbl in window)
            if seq in seen_today:
                continue
            start_hour = window[0][0]
            seen_today.add(seq)
            occurrences.setdefault(seq, []).append((day_key, start_hour))

    declined = set(memory.data.get("declined_habits", []))
    already_suggested = set(memory.data.get("suggested_habits", []))

    for seq, day_hours in occurrences.items():
        if len(day_hours) < min_days:
            continue

        # Check clustering around any anchor hour within +/- hour_tolerance
        best_cluster_days: set[str] = set()
        best_hour = day_hours[0][1]
        for _, anchor_h in day_hours:
            cluster = {
                d for d, h in day_hours
                if min(abs(h - anchor_h), 24 - abs(h - anchor_h)) <= hour_tolerance
            }
            if len(cluster) > len(best_cluster_days):
                best_cluster_days = cluster
                best_hour = anchor_h

        if len(best_cluster_days) >= min_days:
            sig = f"{best_hour:02d}|{'->'.join(seq)}"
            if sig in declined or sig in already_suggested:
                continue
            human_seq = ", ".join(s.replace(":", " ") for s in seq)
            prompt = (
                f"I noticed you often run {human_seq} around {best_hour:02d}:00 "
                f"({len(best_cluster_days)} days). Would you like me to save it as a macro?"
            )
            return HabitSuggestion(
                signature=sig,
                actions=(seq[0], seq[1], seq[2]),
                target_hour=best_hour,
                days_count=len(best_cluster_days),
                prompt=prompt,
            )

    return None


def record_habit_outcome(memory: Memory, signature: str, accepted: bool, mute_forever: bool = False) -> None:
    """Persist one-time habit offer outcome so MXB never nags the user twice."""
    lock = getattr(memory, "_lock", None)
    guard = lock if lock is not None else nullcontext()
    with guard:
        if mute_forever:
            memory.data["habit_suggestions_muted"] = True
        suggested = memory.data.setdefault("suggested_habits", [])
        if signature not in suggested:
            suggested.append(signature)
        if not accepted:
            declined = memory.data.setdefault("declined_habits", [])
            if signature not in declined:
                declined.append(signature)
    memory.save()

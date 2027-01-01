"""Persistent timer and reminder scheduler stored in data/reminders.json."""

from __future__ import annotations

import datetime
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import config
from safety.logger import log_action

_SCHED_LOCK = threading.Lock()
_CANCEL_EVENTS: dict[str, threading.Event] = {}


def _safe_fire_at(item: Any) -> float | None:
    """Safely extract a finite fire_at timestamp from a persisted schedule entry."""
    if not isinstance(item, dict):
        return None
    raw = item.get("fire_at")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _load_raw_items(filepath: Path) -> list[dict[str, Any]]:
    if not filepath.exists():
        return []
    try:
        data = json.loads(filepath.read_text(encoding="utf-8"))
        return [it for it in data if isinstance(it, dict)] if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_raw_items(items: list[dict[str, Any]], filepath: Path) -> None:
    filepath.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = filepath.with_name(f".{filepath.name}.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, filepath)


def remove_scheduled_item(item_id: str, store_path: Path | None = None) -> bool:
    """Cancel and remove a timer/reminder by ID from disk storage."""
    target = store_path or config.REMINDERS_FILE
    cancelled = False
    with _SCHED_LOCK:
        ev = _CANCEL_EVENTS.pop(item_id, None)
        if ev is not None:
            ev.set()
            cancelled = True
        raw = _load_raw_items(target)
        items = [it for it in raw if it.get("id") != item_id]
        removed = len(items) != len(raw)
        if removed:
            _save_raw_items(items, target)
    return cancelled or removed


def list_pending_events(store_path: Path | None = None) -> list[dict[str, Any]]:
    """Return all currently unexpired persisted timers and reminders sorted by fire time."""
    target = store_path or config.REMINDERS_FILE
    now = time.time()
    valid_with_ts: list[tuple[float, dict[str, Any]]] = []
    with _SCHED_LOCK:
        for it in _load_raw_items(target):
            ts = _safe_fire_at(it)
            if ts is not None and ts > now:
                valid_with_ts.append((ts, it))
    valid_with_ts.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in valid_with_ts]


def _spawn_wait_thread(
    item_id: str,
    kind: str,
    delay_seconds: float,
    alert_text: str,
    store_path: Path,
    on_fire: Callable[[str], None] | None = None,
) -> threading.Thread:
    """Spawn a daemon thread waiting cleanly until expiration or cancellation."""
    cancel_event = threading.Event()
    with _SCHED_LOCK:
        _CANCEL_EVENTS[item_id] = cancel_event

    def _worker() -> None:
        try:
            if delay_seconds > 0 and cancel_event.wait(delay_seconds):
                return
            if cancel_event.is_set():
                return
            remove_scheduled_item(item_id, store_path=store_path)
            icon = "⏰" if kind == "timer" else "🔔"
            print(f"\n{icon} {alert_text}", flush=True)
            log_action(f"{kind}_fired", {"id": item_id, "message": alert_text})

            # Respect quiet hours for reminder speech announcements unless urgent timer
            if on_fire:
                if kind == "reminder" and config.is_quiet_hours():
                    log_action("reminder_muted_quiet_hours", {"id": item_id})
                else:
                    on_fire(alert_text)
        finally:
            with _SCHED_LOCK:
                if _CANCEL_EVENTS.get(item_id) is cancel_event:
                    _CANCEL_EVENTS.pop(item_id, None)

    t = threading.Thread(
        target=_worker,
        daemon=True,
        name=f"MXB-{kind.capitalize()}-{item_id}",
    )
    t.start()
    return t


def schedule_event(
    kind: str,
    delay_seconds: float,
    alert_text: str,
    label: str = "",
    on_fire: Callable[[str], None] | None = None,
    store_path: Path | None = None,
) -> str:
    """Persist and schedule a background timer or reminder event."""
    if isinstance(delay_seconds, bool):
        raise ValueError("delay_seconds must be numeric.")
    delay = float(delay_seconds)
    if not math.isfinite(delay) or delay < 0:
        raise ValueError(f"delay_seconds must be finite and non-negative, got {delay_seconds!r}.")

    target = store_path or config.REMINDERS_FILE
    item_id = uuid.uuid4().hex[:8]
    fire_at = time.time() + delay
    record = {
        "id": item_id,
        "kind": kind,
        "label": label,
        "alert_text": alert_text,
        "fire_at": fire_at,
        "due_iso": datetime.datetime.fromtimestamp(fire_at).isoformat(),
    }
    with _SCHED_LOCK:
        items = _load_raw_items(target)
        items.append(record)
        _save_raw_items(items, target)

    _spawn_wait_thread(item_id, kind, delay, alert_text, target, on_fire=on_fire)
    return item_id


def restore_pending_schedules(
    on_fire: Callable[[str], None] | None = None,
    store_path: Path | None = None,
) -> int:
    """Restore unexpired timers/reminders from disk upon startup and prune expired/corrupt entries."""
    target = store_path or config.REMINDERS_FILE
    now = time.time()
    restored = 0
    valid_items: list[dict[str, Any]] = []
    with _SCHED_LOCK:
        raw = _load_raw_items(target)
        for item in raw:
            fire_at = _safe_fire_at(item)
            if fire_at is not None and fire_at > now:
                valid_items.append(item)
        _save_raw_items(valid_items, target)

    for item in valid_items:
        ts = _safe_fire_at(item)
        if ts is None:
            continue
        delay = max(0.1, ts - time.time())
        _spawn_wait_thread(
            item_id=str(item.get("id", uuid.uuid4().hex[:8])),
            kind=str(item.get("kind", "reminder")),
            delay_seconds=delay,
            alert_text=str(item.get("alert_text", "Scheduled alert")),
            store_path=target,
            on_fire=on_fire,
        )
        restored += 1

    if restored:
        log_action("schedules_restored", {"count": restored})
    return restored

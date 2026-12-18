"""Persistent timer and reminder scheduler stored in data/reminders.json."""

from __future__ import annotations

import datetime
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import config
from safety.logger import log_action

_SCHED_LOCK = threading.Lock()


def _load_raw_items(filepath: Path) -> list[dict[str, Any]]:
    if not filepath.exists():
        return []
    try:
        data = json.loads(filepath.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_raw_items(items: list[dict[str, Any]], filepath: Path) -> None:
    filepath.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = filepath.with_name(f".{filepath.name}.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, filepath)


def remove_scheduled_item(item_id: str, store_path: Path | None = None) -> None:
    """Remove a timer/reminder by ID from disk storage."""
    target = store_path or config.REMINDERS_FILE
    with _SCHED_LOCK:
        items = [it for it in _load_raw_items(target) if it.get("id") != item_id]
        _save_raw_items(items, target)


def list_pending_events(store_path: Path | None = None) -> list[dict[str, Any]]:
    """Return all currently unexpired persisted timers and reminders sorted by fire time."""
    target = store_path or config.REMINDERS_FILE
    now = time.time()
    with _SCHED_LOCK:
        items = [it for it in _load_raw_items(target) if float(it.get("fire_at", 0)) > now]
    items.sort(key=lambda it: float(it.get("fire_at", 0)))
    return items


def _spawn_wait_thread(
    item_id: str,
    kind: str,
    delay_seconds: float,
    alert_text: str,
    store_path: Path,
    on_fire: Callable[[str], None] | None = None,
) -> threading.Thread:
    """Spawn a daemon thread sleeping cleanly until expiration, then trigger alert."""

    def _worker() -> None:
        if delay_seconds > 0:
            time.sleep(delay_seconds)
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
    target = store_path or config.REMINDERS_FILE
    item_id = uuid.uuid4().hex[:8]
    fire_at = time.time() + max(0.0, float(delay_seconds))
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

    _spawn_wait_thread(item_id, kind, float(delay_seconds), alert_text, target, on_fire=on_fire)
    return item_id


def restore_pending_schedules(
    on_fire: Callable[[str], None] | None = None,
    store_path: Path | None = None,
) -> int:
    """Restore unexpired timers/reminders from disk upon startup and prune expired entries."""
    target = store_path or config.REMINDERS_FILE
    now = time.time()
    restored = 0
    with _SCHED_LOCK:
        raw = _load_raw_items(target)
        valid_items = []
        for item in raw:
            fire_at = float(item.get("fire_at", 0))
            if fire_at > now:
                valid_items.append(item)
        _save_raw_items(valid_items, target)

    for item in valid_items:
        delay = max(0.1, float(item["fire_at"]) - time.time())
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

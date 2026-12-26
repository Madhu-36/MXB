"""Thread-safe structured action logger for MXB."""

from __future__ import annotations

import datetime
import json
import threading
from pathlib import Path
from typing import Any

import config

_LOG_LOCK = threading.Lock()


MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB per log file
_BULKY_LOG_KEYS = frozenset({"content", "text", "value", "detail", "output"})
_MAX_BULKY_CHARS = 240
_MAX_GENERIC_STR_CHARS = 1200


def sanitize_log_payload(obj: Any) -> Any:
    """Return a copy of obj with oversized text payloads redacted/truncated for logs."""
    if isinstance(obj, dict):
        sanitized: dict[Any, Any] = {}
        for k, v in obj.items():
            key_lower = str(k).strip().lower()
            if key_lower in _BULKY_LOG_KEYS and isinstance(v, str) and len(v) > _MAX_BULKY_CHARS:
                sanitized[k] = f"{v[:_MAX_BULKY_CHARS]}... [truncated {len(v)} chars]"
            else:
                sanitized[k] = sanitize_log_payload(v)
        return sanitized
    if isinstance(obj, list):
        return [sanitize_log_payload(item) for item in obj[:50]]
    if isinstance(obj, str) and len(obj) > _MAX_GENERIC_STR_CHARS:
        return f"{obj[:_MAX_GENERIC_STR_CHARS]}... [truncated {len(obj)} chars]"
    return obj


def _rotate_if_oversized(target_file: Path, max_bytes: int = MAX_LOG_BYTES) -> None:
    """Rotate target_file -> target_file.1 if size meets or exceeds max_bytes."""
    if max_bytes <= 0 or not target_file.exists():
        return
    try:
        if target_file.stat().st_size >= max_bytes:
            backup = target_file.with_name(f"{target_file.name}.1")
            target_file.replace(backup)
    except OSError:
        pass


def append_jsonl(target_file: Path, entry: dict[str, Any], max_bytes: int = MAX_LOG_BYTES) -> None:
    """Safely serialize and append one sanitized JSON line with rotation and locking."""
    safe_entry = sanitize_log_payload(entry)
    line = json.dumps(safe_entry, ensure_ascii=False, default=str) + "\n"

    with _LOG_LOCK:
        try:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_oversized(target_file, max_bytes=max_bytes)
            with open(target_file, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError as exc:
            print(f"[LOG ERROR] Could not write to {target_file}: {exc}")


def log_action(
    action: str,
    details: dict[str, Any] | None = None,
    log_file: Path | None = None,
) -> None:
    """Append a structured JSONL entry to the persistent action log.

    Args:
        action: Identifier for the action (e.g., 'startup', 'open_app', 'blocked_app').
        details: Optional arbitrary key-value payload associated with the action.
        log_file: Optional explicit target log file path.
    """
    target_file = log_file or config.LOG_FILE
    entry = {
        "timestamp": datetime.datetime.now().isoformat(),
        "action": action,
        "details": details or {},
    }
    append_jsonl(target_file, entry)

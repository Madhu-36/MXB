"""Thread-safe structured action logger for MXB."""

from __future__ import annotations

import datetime
import json
import threading
from pathlib import Path
from typing import Any

import config

_LOG_LOCK = threading.Lock()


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
    line = json.dumps(entry, ensure_ascii=False) + "\n"

    with _LOG_LOCK:
        try:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            with open(target_file, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError as exc:
            print(f"[LOG ERROR] Could not write to {target_file}: {exc}")

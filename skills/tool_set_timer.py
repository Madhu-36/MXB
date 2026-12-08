"""Tool: Set a countdown timer with voice alert."""

from __future__ import annotations

import threading
import time
from typing import Any

from safety.logger import log_action
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="set_timer",
    description="Set a countdown timer in seconds, minutes, or hours.",
    args_schema={
        "type": "object",
        "properties": {
            "duration": {"type": "integer", "description": "Number of units"},
            "unit": {"type": "string", "enum": ["second", "minute", "hour"], "default": "minute"},
            "label": {"type": "string", "description": "Optional label for timer", "default": ""},
        },
        "required": ["duration"],
    },
    risk_tier=RiskTier.SAFE,
)
def set_timer(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    try:
        duration = int(args.get("duration", 1))
    except (ValueError, TypeError):
        return ToolResult(success=False, error="Timer duration must be a whole number.")

    unit = args.get("unit", "minute").lower()
    label = args.get("label", "").strip()

    multipliers = {"second": 1, "minute": 60, "hour": 3600}
    if unit not in multipliers:
        return ToolResult(success=False, error=f"Invalid timer unit: '{unit}'")

    if duration <= 0:
        return ToolResult(success=False, error="Timer duration must be greater than zero.")

    total_seconds = duration * multipliers[unit]
    if total_seconds > 86400:
        return ToolResult(success=False, error="Timer duration exceeds maximum limit of 24 hours.")

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would set timer for {duration} {unit}(s)")

    def _worker():
        time.sleep(total_seconds)
        msg = f"Timer complete for {duration} {unit}{'s' if duration != 1 else ''}!"
        if label:
            msg = f"Timer for '{label}' is done!"
        print(f"\n⏰ {msg}")
        context.say(msg)
        log_action("timer_fired", {"seconds": total_seconds, "label": label})

    threading.Thread(target=_worker, daemon=True, name="MXB-Timer").start()
    log_action("timer_set", {"seconds": total_seconds, "label": label})
    return ToolResult(success=True, message=f"Timer set for {duration} {unit}{'s' if duration != 1 else ''}.")

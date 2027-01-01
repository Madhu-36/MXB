"""Tool: Schedule a spoken reminder message after a duration."""

from __future__ import annotations

import math
from typing import Any

from core.scheduler import schedule_event
from safety.logger import log_action
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="set_reminder",
    description="Set a spoken reminder message after a specified duration in minutes.",
    args_schema={
        "type": "object",
        "properties": {
            "message": {"type": "string", "description": "Reminder text to speak"},
            "minutes": {"type": "number", "description": "Minutes from now", "default": 5},
        },
        "required": ["message"],
    },
    risk_tier=RiskTier.SAFE,
)
def set_reminder(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    msg = str(args.get("message") or "").strip()
    if not msg:
        return ToolResult(success=False, error="Reminder message cannot be empty.")

    raw_minutes = args.get("minutes", 5)
    if isinstance(raw_minutes, bool):
        return ToolResult(success=False, error="Reminder minutes must be numeric.")
    try:
        minutes = float(raw_minutes)
    except (ValueError, TypeError):
        return ToolResult(success=False, error="Reminder minutes must be numeric.")

    if not math.isfinite(minutes) or minutes <= 0:
        return ToolResult(success=False, error="Reminder delay must be a finite number greater than zero minutes.")
    if minutes > 1440:
        return ToolResult(success=False, error="Reminder delay exceeds maximum limit of 24 hours (1440 minutes).")

    total_seconds = max(1, int(round(minutes * 60)))
    mins_label = f"{minutes:g} minute{'' if minutes == 1 else 's'}"

    if context.dry_run:
        return ToolResult(
            success=True,
            message=f"[Dry-Run] Would set reminder '{msg}' in {mins_label}",
            data={"minutes": minutes, "seconds": total_seconds, "dry_run": True},
        )

    reminder_alert = f"Reminder: {msg}"
    event_id = schedule_event(
        kind="reminder",
        delay_seconds=total_seconds,
        alert_text=reminder_alert,
        label=msg,
        on_fire=context.say,
    )
    log_action("reminder_scheduled", {"message": msg, "minutes": minutes, "id": event_id})
    return ToolResult(
        success=True,
        output=event_id,
        message=f"Reminder set for {mins_label}.",
        data={"event_id": event_id, "minutes": minutes, "seconds": total_seconds},
    )

"""Tool: Schedule a spoken reminder message after a duration."""

from __future__ import annotations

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
    msg = args.get("message", "").strip()
    if not msg:
        return ToolResult(success=False, error="Reminder message cannot be empty.")

    try:
        minutes = float(args.get("minutes", 5))
    except (ValueError, TypeError):
        return ToolResult(success=False, error="Reminder minutes must be numeric.")

    if minutes <= 0:
        return ToolResult(success=False, error="Reminder delay must be greater than zero minutes.")
    if minutes > 1440:
        return ToolResult(success=False, error="Reminder delay exceeds maximum limit of 24 hours (1440 minutes).")

    total_seconds = int(minutes * 60)

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would set reminder '{msg}' in {minutes} min")

    reminder_alert = f"Reminder: {msg}"
    schedule_event(
        kind="reminder",
        delay_seconds=total_seconds,
        alert_text=reminder_alert,
        label=msg,
        on_fire=context.say,
    )
    log_action("reminder_scheduled", {"message": msg, "minutes": minutes})
    return ToolResult(success=True, message=f"Reminder set for {minutes:.0f} minute(s).")

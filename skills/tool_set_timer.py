"""Tool: Set a countdown timer with voice alert."""

from __future__ import annotations

from typing import Any

from core.scheduler import schedule_event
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
    raw_duration = args.get("duration", 1)
    if isinstance(raw_duration, bool):
        return ToolResult(success=False, error="Timer duration must be a whole number.")
    try:
        duration = int(raw_duration)
    except (ValueError, TypeError):
        return ToolResult(success=False, error="Timer duration must be a whole number.")

    unit = str(args.get("unit") or "minute").strip().lower().rstrip("s")
    label = str(args.get("label") or "").strip()

    multipliers = {"second": 1, "minute": 60, "hour": 3600}
    if unit not in multipliers:
        return ToolResult(success=False, error=f"Invalid timer unit: '{unit}'")

    if duration <= 0:
        return ToolResult(success=False, error="Timer duration must be greater than zero.")

    total_seconds = duration * multipliers[unit]
    if total_seconds > 86400:
        return ToolResult(success=False, error="Timer duration exceeds maximum limit of 24 hours.")

    if context.dry_run:
        return ToolResult(
            success=True,
            message=f"[Dry-Run] Would set timer for {duration} {unit}{'s' if duration != 1 else ''}",
            data={"seconds": total_seconds, "label": label, "dry_run": True},
        )

    alert_msg = (
        f"Timer for '{label}' is done!"
        if label
        else f"Timer complete for {duration} {unit}{'s' if duration != 1 else ''}!"
    )
    event_id = schedule_event(
        kind="timer",
        delay_seconds=total_seconds,
        alert_text=alert_msg,
        label=label,
        on_fire=context.say,
    )
    log_action("timer_set", {"seconds": total_seconds, "label": label, "id": event_id})
    return ToolResult(
        success=True,
        output=event_id,
        message=f"Timer set for {duration} {unit}{'s' if duration != 1 else ''}.",
        data={"event_id": event_id, "seconds": total_seconds, "label": label},
    )

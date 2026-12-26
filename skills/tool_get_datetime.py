"""Tool: Query current date, time, day of week, or relative future dates."""

from __future__ import annotations

import datetime
from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool

WEEKDAYS: dict[str, int] = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

WEEKDAY_ABBREVS: dict[str, str] = {
    "mon": "monday", "tue": "tuesday", "tues": "tuesday",
    "wed": "wednesday", "thu": "thursday", "thur": "thursday", "thurs": "thursday",
    "fri": "friday", "sat": "saturday", "sun": "sunday",
}


@register_tool(
    name="get_datetime",
    description="Retrieve current date, time, day of the week, or calculate relative future dates.",
    args_schema={
        "type": "object",
        "properties": {
            "query_type": {
                "type": "string",
                "enum": ["date", "time", "day", "tomorrow", "relative"],
                "description": "Specific datetime information to retrieve",
                "default": "date",
            },
            "relative_day": {
                "type": "string",
                "description": "Target weekday for relative queries (e.g., 'Friday')",
            },
        },
    },
    risk_tier=RiskTier.SAFE,
)
def get_datetime(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_type = str(args.get("query_type") or "date").strip().lower()
    alias_map = {"today": "date", "now": "time"}
    query_type = alias_map.get(raw_type, raw_type)
    now = datetime.datetime.now()

    if query_type == "time":
        time_str = now.strftime("%I:%M %p")
        return ToolResult(success=True, output=time_str, message=f"Current time is {time_str}")

    if query_type == "day":
        day_str = now.strftime("%A")
        return ToolResult(success=True, output=day_str, message=f"Today is {day_str}")

    if query_type == "tomorrow":
        tom = now.date() + datetime.timedelta(days=1)
        tom_str = tom.strftime("%A, %B %d, %Y")
        return ToolResult(success=True, output=tom_str, message=f"Tomorrow is {tom_str}")

    if query_type == "relative":
        target_name = (args.get("relative_day") or "friday").strip().lower()
        if target_name.startswith("next "):
            target_name = target_name[5:].strip()
        target_name = WEEKDAY_ABBREVS.get(target_name, target_name)
        if target_name not in WEEKDAYS:
            return ToolResult(
                success=False,
                error=f"Unrecognized weekday: '{target_name}'",
                message=f"Sorry, I don't recognize '{target_name}' as a day of the week.",
            )
        target_idx = WEEKDAYS[target_name]
        today_idx = now.weekday()
        days_ahead = (target_idx - today_idx) % 7
        if days_ahead <= 0:
            days_ahead += 7
        rel_date = now.date() + datetime.timedelta(days=days_ahead)
        rel_str = rel_date.strftime("%B %d, %Y")
        return ToolResult(
            success=True,
            output=rel_str,
            message=f"Next {target_name.capitalize()} is {rel_str}",
        )

    # Default: full current date
    date_str = now.strftime("%A, %B %d, %Y")
    return ToolResult(success=True, output=date_str, message=f"Today is {date_str}")

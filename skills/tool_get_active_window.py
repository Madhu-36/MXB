"""Tool: Retrieve title and process of the currently focused desktop window."""

from __future__ import annotations

import ctypes
from typing import Any

from core.window_control import get_foreground_window_title
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="get_active_window",
    description="Retrieve the title of the currently focused/active desktop window.",
    args_schema={
        "type": "object",
        "properties": {},
    },
    risk_tier=RiskTier.SAFE,
)
def get_active_window(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    title = get_foreground_window_title()
    return ToolResult(
        success=True,
        output={"title": title},
        message=f"Active window: '{title}'" if title else "No active window detected.",
    )

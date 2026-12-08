"""Tool: Retrieve title and process of the currently focused desktop window."""

from __future__ import annotations

import ctypes
from typing import Any

from core.window_control import get_foreground_window_process_name, get_foreground_window_title
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="get_active_window",
    description="Retrieve the title and process name of the currently focused/active desktop window.",
    args_schema={
        "type": "object",
        "properties": {},
    },
    risk_tier=RiskTier.SAFE,
)
def get_active_window(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    title = get_foreground_window_title()
    process_name = get_foreground_window_process_name()

    if title and process_name:
        msg = f"Active window: '{title}' ({process_name})"
    elif title:
        msg = f"Active window: '{title}'"
    elif process_name:
        msg = f"Active process: '{process_name}'"
    else:
        msg = "No active window detected."

    return ToolResult(
        success=True,
        output={"title": title, "process_name": process_name},
        message=msg,
    )

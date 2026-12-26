"""Tool: Bring an existing application window to the foreground."""

from __future__ import annotations

import time
from typing import Any

from core.window_control import bring_window_to_front, find_windows_matching, get_foreground_window_title
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


def verify_focus_window(args: dict[str, Any], result: ToolResult, context: ToolExecutionContext) -> bool:
    if not result.success:
        return False
    if context.dry_run:
        return True
    target = str(args.get("window_title") or "").strip().lower()
    if not target:
        return False
    time.sleep(0.15)
    return target in get_foreground_window_title().lower()


@register_tool(
    name="focus_window",
    description="Bring a running window matching the given title substring to the foreground.",
    args_schema={
        "type": "object",
        "properties": {
            "window_title": {"type": "string", "description": "Substring of target window title"},
        },
        "required": ["window_title"],
    },
    risk_tier=RiskTier.SAFE,
    verify_fn=verify_focus_window,
)
def focus_window(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    target = args.get("window_title", "").strip()
    if not target:
        return ToolResult(success=False, error="Window title substring is required.")

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would focus window matching '{target}'")

    matches = find_windows_matching(target)
    if not matches:
        return ToolResult(success=False, message=f"No open window found matching '{target}'.", error="Window not found")

    for hwnd in matches[:3]:
        if bring_window_to_front(hwnd):
            return ToolResult(success=True, output=hwnd, message=f"Brought '{target}' window to foreground.")
    return ToolResult(success=False, message=f"Could not focus '{target}' window.", error="Focus failed")

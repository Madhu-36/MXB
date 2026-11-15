"""Tool: Type text into the verified active application window."""

from __future__ import annotations

from typing import Any

from core.window_control import type_safely_into_foreground
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="type_text",
    description="Type keystrokes into the active window, only if title matches expected_app.",
    args_schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to type"},
            "expected_app": {"type": "string", "description": "Expected application title substring"},
        },
        "required": ["text", "expected_app"],
    },
    risk_tier=RiskTier.SAFE,
)
def type_text(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    text = args.get("text", "")
    expected = args.get("expected_app", "").strip()

    if not expected:
        return ToolResult(success=False, error="expected_app must be specified to prevent misdirected typing.")

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would type {len(text)} chars into '{expected}' window.")

    success, msg = type_safely_into_foreground(text, expected)
    if success:
        return ToolResult(success=True, message=msg)
    return ToolResult(success=False, error=msg, message=msg)

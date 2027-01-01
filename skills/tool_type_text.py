"""Tool: Type text into the verified active application window."""

from __future__ import annotations

from typing import Any

from core.window_control import get_foreground_window_title, type_safely_into_foreground
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


def verify_type_text(args: dict[str, Any], result: ToolResult, context: ToolExecutionContext) -> bool:
    """Verify typing succeeded and target window remained focused."""
    if context.dry_run:
        return True
    if not result.success:
        return False
    expected = args.get("expected_app", "").strip().lower()
    if not expected:
        return False
    return expected in get_foreground_window_title().lower()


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
    verify_fn=verify_type_text,
)
def type_text(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    text = args.get("text", "")
    expected_raw = args.get("expected_app", "")
    if not isinstance(text, str):
        return ToolResult(success=False, error="Text to type must be a string.")
    if not isinstance(expected_raw, str):
        return ToolResult(success=False, error="expected_app must be a string.")
    expected = expected_raw.strip()

    if not expected:
        return ToolResult(success=False, error="expected_app must be specified to prevent misdirected typing.")

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would type {len(text)} chars into '{expected}' window.")

    if context.is_abort_requested:
        success, msg = type_safely_into_foreground(text, expected, abort_check=context.is_abort_requested)
    else:
        success, msg = type_safely_into_foreground(text, expected)
    if success:
        return ToolResult(success=True, message=msg)
    return ToolResult(success=False, error=msg, message=msg)

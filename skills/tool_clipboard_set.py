"""Tool: Copy text onto the Windows clipboard."""

from __future__ import annotations

from typing import Any

from core.clipboard import set_clipboard_text
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="clipboard_set",
    description="Copy text to the system clipboard.",
    args_schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to place on clipboard"},
        },
        "required": ["text"],
    },
    risk_tier=RiskTier.SAFE,
)
def clipboard_set(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    text = args.get("text", "")
    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would copy {len(text)} chars to clipboard.")

    success = set_clipboard_text(text)
    if success:
        return ToolResult(success=True, message=f"Copied text to clipboard.")
    return ToolResult(success=False, error="Failed to open clipboard", message="Could not copy to clipboard.")

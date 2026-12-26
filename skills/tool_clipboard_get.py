"""Tool: Retrieve text currently stored on the Windows clipboard."""

from __future__ import annotations

from typing import Any

from core.clipboard import get_clipboard_text
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="clipboard_get",
    description="Read text from the system clipboard.",
    args_schema={"type": "object", "properties": {}},
    risk_tier=RiskTier.SAFE,
)
def clipboard_get(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    text = get_clipboard_text() or ""
    truncated = text[:500]
    data = {"dry_run": True} if context.dry_run else {}
    return ToolResult(
        success=True,
        output=text,
        message=f"Clipboard text ({len(text)} chars): '{truncated}'" if text else "Clipboard is empty.",
        data=data,
    )

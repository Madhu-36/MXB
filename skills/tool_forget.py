"""Tool: Remove a fact or preference from persistent memory."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="forget",
    description="Remove a previously stored fact or preference from persistent memory.",
    args_schema={
        "type": "object",
        "properties": {
            "key": {"type": "string", "description": "Subject or phrase to forget"},
        },
        "required": ["key"],
    },
    risk_tier=RiskTier.SAFE,
)
def forget(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    key = args.get("key", "").strip().lower()

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would forget '{key}'")

    removed = False
    facts = context.memory.data.get("facts", {})
    if key in facts:
        del facts[key]
        removed = True

    corrections = context.memory.data.get("corrections", {})
    if key in corrections:
        del corrections[key]
        removed = True

    if removed:
        context.memory.save()
        return ToolResult(success=True, message=f"Forgot '{key}'.")
    return ToolResult(success=True, message=f"No memory found for '{key}'.")

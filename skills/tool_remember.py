"""Tool: Store a user preference, fact, or correction in persistent memory."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="remember",
    description="Store a user preference, fact, or phrase correction in persistent memory.",
    args_schema={
        "type": "object",
        "properties": {
            "key": {"type": "string", "description": "Subject or trigger phrase"},
            "value": {"type": "string", "description": "Information, preference, or correction to store"},
            "category": {"type": "string", "enum": ["preference", "fact", "correction"], "default": "preference"},
        },
        "required": ["key", "value"],
    },
    risk_tier=RiskTier.SAFE,
)
def remember(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    key = args.get("key", "").strip().lower()
    val = args.get("value", "").strip()
    cat = args.get("category", "preference").lower()

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would remember {cat}: {key} -> {val}")

    if cat == "correction":
        context.memory.set_correction(key, val)
    else:
        facts = context.memory.data.setdefault("facts", {})
        facts[key] = val
        context.memory.save()

    return ToolResult(success=True, message=f"Remembered: '{key}' is '{val}'.")

"""Tool: Store a user preference, fact, or correction in persistent memory."""

from __future__ import annotations

from typing import Any

from memory.store import is_sensitive_secret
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

    if not key or not val:
        return ToolResult(success=False, error="Both memory key and value are required.")

    if is_sensitive_secret(key, val):
        return ToolResult(
            success=False,
            error="Security policy blocks storing passwords, API keys, or secrets in memory.",
            message="I can't save passwords, API keys, or secrets in memory.",
        )

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would remember {cat}: {key} -> {val}")

    try:
        if cat == "correction":
            context.memory.set_correction(key, val)
        else:
            context.memory.set_fact(key, val)
    except ValueError as exc:
        return ToolResult(success=False, error=str(exc), message=str(exc))

    return ToolResult(success=True, message=f"Remembered: '{key}' is '{val}'.")

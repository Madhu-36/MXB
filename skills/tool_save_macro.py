"""Tool: Save a validated list of steps as a reusable named macro."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="save_macro",
    description="Save a sequence of tool steps as a reusable named macro.",
    args_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Unique macro name"},
            "steps": {
                "type": "array",
                "items": {"type": "object"},
                "description": "List of tool execution steps",
            },
        },
        "required": ["name", "steps"],
    },
    risk_tier=RiskTier.SAFE,
)
def save_macro(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    name = args.get("name", "").strip().lower()
    steps = args.get("steps", [])

    if not name:
        return ToolResult(success=False, error="Macro name is required.")
    if not steps:
        return ToolResult(success=False, error="Macro steps cannot be empty.")

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would save macro '{name}' with {len(steps)} steps.")

    macros = context.memory.data.setdefault("macros", {})
    macros[name] = steps
    context.memory.save()
    return ToolResult(success=True, message=f"Saved macro '{name}' with {len(steps)} steps.")

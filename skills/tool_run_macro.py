"""Tool: Replay a saved macro (steps are re-validated on execution)."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="run_macro",
    description="Retrieve a saved macro's steps to be re-validated and executed.",
    args_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Macro name to retrieve"},
        },
        "required": ["name"],
    },
    risk_tier=RiskTier.SAFE,
)
def run_macro(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    name = args.get("name", "").strip().lower()
    macros = context.memory.data.get("macros", {})
    if name not in macros:
        return ToolResult(success=False, error=f"Macro '{name}' not found.", message=f"Macro '{name}' does not exist.")

    steps = macros[name]
    return ToolResult(
        success=True,
        output=steps,
        message=f"Retrieved macro '{name}' ({len(steps)} steps).",
    )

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
    from core.validator import validate_plan

    name = args.get("name", "").strip().lower()
    steps = args.get("steps", [])

    if not name:
        return ToolResult(success=False, error="Macro name is required.")
    if not isinstance(steps, list) or not steps:
        return ToolResult(success=False, error="Macro steps cannot be empty.")

    # Disallow recursive or self-modifying macro steps
    for idx, step in enumerate(steps):
        if isinstance(step, dict) and step.get("tool") in ("run_macro", "save_macro"):
            return ToolResult(
                success=False,
                error=f"Step {idx + 1} cannot invoke '{step.get('tool')}' inside a macro.",
                message="Macros cannot invoke or modify other macros.",
            )

    # Validate step schemas & block forbidden tools before persisting
    val = validate_plan(
        {"understood": f"Macro {name}", "confidence": 1.0, "steps": steps},
        custom_folders=context.memory.data.get("favourite_folders", {}),
        custom_whitelist=set(context.memory.get_app_whitelist()),
    )
    if not val.is_valid:
        err_msg = "; ".join(val.errors)
        return ToolResult(
            success=False,
            error=err_msg,
            message=f"Macro '{name}' rejected: {err_msg}",
        )

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would save macro '{name}' with {len(steps)} steps.")

    try:
        context.memory.save_macro(name, steps)
    except ValueError as exc:
        return ToolResult(success=False, error=str(exc), message=str(exc))
    return ToolResult(success=True, message=f"Saved macro '{name}' with {len(steps)} steps.")

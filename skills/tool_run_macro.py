"""Tool: Replay a saved macro (steps are re-validated and executed safely)."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="run_macro",
    description="Re-validate and execute a saved macro's steps.",
    args_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Macro name to replay"},
        },
        "required": ["name"],
    },
    risk_tier=RiskTier.SAFE,
)
def run_macro(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    from core.executor import execute_plan
    from core.validator import validate_plan

    if getattr(context, "_macro_depth", 0) >= 1:
        return ToolResult(
            success=False,
            error="Recursive macro execution is forbidden.",
            message="Cannot execute nested macros.",
        )

    name = args.get("name", "").strip().lower()
    steps = (
        context.memory.get_macro(name)
        if hasattr(context.memory, "get_macro")
        else context.memory.data.get("macros", {}).get(name)
    )
    if steps is None:
        return ToolResult(success=False, error=f"Macro '{name}' not found.", message=f"Macro '{name}' does not exist.")

    if not isinstance(steps, list) or not steps:
        return ToolResult(success=False, error=f"Macro '{name}' has no valid steps.")

    for step in steps:
        if isinstance(step, dict) and step.get("tool") in ("run_macro", "save_macro"):
            return ToolResult(
                success=False,
                error="Recursive macro step blocked.",
                message=f"Macro '{name}' contains disallowed recursive step.",
            )

    # Re-validate macro steps under current security rules, whitelist, and folders
    macro_plan = {
        "understood": f"Run macro '{name}'",
        "confidence": 1.0,
        "steps": steps,
        "reply": f"Completed macro '{name}' ({len(steps)} steps).",
    }
    val = validate_plan(
        macro_plan,
        custom_folders=context.memory.data.get("favourite_folders", {}),
        custom_whitelist=set(context.memory.get_app_whitelist()),
    )
    if not val.is_valid:
        err_msg = "; ".join(val.errors)
        return ToolResult(
            success=False,
            error=err_msg,
            message=f"Macro '{name}' blocked during re-validation: {err_msg}",
        )

    macro_ctx = ToolExecutionContext(
        memory=context.memory,
        speaker=context.speaker,
        confirm_callback=context.confirm_callback,
        is_abort_requested=context.is_abort_requested,
        dry_run=context.dry_run,
        recent_actions=context.recent_actions,
        hud=context.hud,
        plan_confirmed=False,  # Always enforce ASK gate cleanly for replayed macros
        _macro_depth=getattr(context, "_macro_depth", 0) + 1,
    )
    exec_res = execute_plan(val, macro_ctx)
    return ToolResult(
        success=exec_res.success,
        output=exec_res.step_results,
        message=exec_res.reply,
        error=exec_res.error_message,
    )

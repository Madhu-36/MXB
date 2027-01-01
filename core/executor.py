"""Plan Executor for MXB with per-step verification and kill switch checks."""

from __future__ import annotations

import datetime
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import config
from core.validator import PlanValidationResult
from safety.logger import log_action
from skills import get_all_tools, load_all_skills
from skills.base import RiskTier, Tool, ToolExecutionContext, ToolResult


@dataclass
class PlanExecutionResult:
    """Detailed outcome of executing a plan."""

    success: bool
    reply: str
    step_results: list[dict[str, Any]] = field(default_factory=list)
    aborted: bool = False
    failed_step_index: int | None = None
    error_message: str | None = None
    detail: str | None = None
    already_printed: bool = False


def _log_action_record(record: dict[str, Any]) -> None:
    """Log plan and tool execution records to data/actions.log and action_log.jsonl."""
    from safety.logger import append_jsonl

    payload = {**record, "timestamp": datetime.datetime.now().isoformat()}
    append_jsonl(config.ACTIONS_LOG, payload)
    log_action("plan_execution", payload)


def execute_plan(
    validation_result: PlanValidationResult,
    context: ToolExecutionContext,
) -> PlanExecutionResult:
    """Execute a validated plan step-by-step with real-time verification and abort checks.

    Args:
        validation_result: Output from validate_plan().
        context: ToolExecutionContext containing memory, speaker, and callbacks.

    Returns:
        PlanExecutionResult detailing execution status, replies, and per-step verification.
    """
    load_all_skills()
    available_tools = get_all_tools()
    plan = validation_result.sanitized_plan

    # Defense-in-depth: refuse direct calls with invalid or BLOCKED validation results
    if not validation_result.is_valid or validation_result.overall_risk == RiskTier.BLOCKED:
        err_msg = "; ".join(validation_result.errors) or "Plan failed validation or is BLOCKED."
        _log_action_record({
            "plan": plan.get("understood") if isinstance(plan, dict) else None,
            "status": "rejected_at_executor",
            "error": err_msg,
        })
        return PlanExecutionResult(
            success=False,
            reply="I cannot execute a blocked or invalid plan.",
            error_message=err_msg,
        )

    # Print plan to screen
    print("\n" + "=" * 50)
    print(f"📋 Plan: {plan.get('understood', 'Executing request')}")
    print("=" * 50)
    for hstep in validation_result.human_steps:
        print(f"  {hstep}")
    print("=" * 50 + "\n")

    if context.hud and hasattr(context.hud, "set_plan"):
        context.hud.set_plan(
            title=plan.get("understood", ""),
            step_descriptions=[h.strip() for h in validation_result.human_steps],
        )

    # If clarifying question, simply speak it and return
    clarify = plan.get("clarify")
    if clarify:
        print(f"MXB> {clarify}", flush=True)
        if context.hud and hasattr(context.hud, "set_reply"):
            context.hud.set_reply(clarify)
        context.say(clarify)
        return PlanExecutionResult(success=True, reply=clarify, already_printed=True)

    # Risk gate: If ASK tier, ask for spoken or CLI confirmation
    if validation_result.overall_risk == RiskTier.ASK:
        prompt_text = validation_result.ask_summary or "This plan requires your confirmation to proceed. Go ahead?"
        # Speak confirmation prompt
        if context.hud and hasattr(context.hud, "set_reply"):
            context.hud.set_reply(prompt_text)
        context.say(prompt_text)
        if context.confirm_callback:
            approved = context.confirm_callback(prompt_text)
        else:
            approved = False

        if not approved:
            cancel_reply = "Action cancelled."
            print(f"MXB> {cancel_reply}", flush=True)
            if context.hud and hasattr(context.hud, "set_reply"):
                context.hud.set_reply(cancel_reply)
            context.say(cancel_reply)
            _log_action_record({
                "plan": plan.get("understood"),
                "status": "cancelled_by_user",
                "risk": validation_result.overall_risk.value,
            })
            return PlanExecutionResult(
                success=False,
                reply=cancel_reply,
                error_message="User denied confirmation",
                already_printed=True,
            )
        else:
            context.plan_confirmed = True

    # Speak immediate acknowledgement ("On it") so there is no silent pause
    if not context.dry_run:
        context.say("On it.")

    steps = plan.get("steps", [])
    step_results: list[dict[str, Any]] = []
    overall_detail: str | None = None

    # Execute each step in order
    for idx, step in enumerate(steps):
        step_num = idx + 1
        tool_name = step.get("tool", "")
        args = step.get("args", {})

        if context.hud and hasattr(context.hud, "update_step"):
            from hud.state import StepStatus
            context.hud.update_step(step_num, StepStatus.RUNNING)

        # Check emergency kill switch before step
        if context.is_abort_requested and context.is_abort_requested():
            abort_msg = "Operation aborted by kill switch."
            print(f"\n⚠️ [Kill Switch] {abort_msg}")
            if context.hud and hasattr(context.hud, "update_step"):
                from hud.state import StepStatus
                context.hud.update_step(step_num, StepStatus.FAILED, error="Aborted")
            context.say("Stopped.")
            _log_action_record({
                "plan": plan.get("understood"),
                "status": "aborted",
                "step": step_num,
                "tool": tool_name,
            })
            return PlanExecutionResult(
                success=False,
                reply="Stopped.",
                aborted=True,
                failed_step_index=idx,
                error_message=abort_msg,
            )

        tool = available_tools.get(tool_name)
        if not tool:
            err = f"Tool '{tool_name}' missing during execution."
            if context.hud and hasattr(context.hud, "update_step"):
                from hud.state import StepStatus
                context.hud.update_step(step_num, StepStatus.FAILED, error=err)
            return PlanExecutionResult(success=False, reply="Failed to find tool.", failed_step_index=idx, error_message=err)

        print(f"▶ Step {step_num}/{len(steps)}: Running {tool_name}...")
        t_start = time.time()

        try:
            # 1. Execute
            res: ToolResult = tool.execute(args, context)

            # 2. Verify
            verified = tool.verify(args, res, context)
            elapsed = time.time() - t_start

            step_log = {
                "step": step_num,
                "tool": tool_name,
                "args": args,
                "success": res.success,
                "verified": verified,
                "message": res.message,
                "error": res.error,
                "elapsed_sec": round(elapsed, 3),
            }
            step_results.append(step_log)

            # Capture extended detail if returned (e.g. from answer tool)
            res_data = getattr(res, "data", None)
            if res_data and "detail" in res_data:
                overall_detail = res_data["detail"]
                if context.hud and hasattr(context.hud, "set_detail"):
                    context.hud.set_detail(overall_detail)

            if not res.success or not verified:
                failure_msg = res.error or res.message or f"Verification failed for {tool_name}."
                print(f"❌ Step {step_num} failed: {failure_msg}")
                if context.hud and hasattr(context.hud, "update_step"):
                    from hud.state import StepStatus
                    context.hud.update_step(step_num, StepStatus.FAILED, error=failure_msg)
                _log_action_record({
                    "plan": plan.get("understood"),
                    "status": "step_failed",
                    "step": step_num,
                    "tool": tool_name,
                    "error": failure_msg,
                })
                fail_reply = f"Sorry, step {step_num} ({tool_name}) failed: {failure_msg}"
                return PlanExecutionResult(
                    success=False,
                    reply=fail_reply,
                    step_results=step_results,
                    failed_step_index=idx,
                    error_message=failure_msg,
                )

            if context.hud and hasattr(context.hud, "update_step"):
                from hud.state import StepStatus
                context.hud.update_step(step_num, StepStatus.OK)

            print(f"✔ Step {step_num} complete: {res.message}")

        except Exception as exc:
            elapsed = time.time() - t_start
            print(f"❌ Step {step_num} crashed with exception: {exc}")
            if context.hud and hasattr(context.hud, "update_step"):
                from hud.state import StepStatus
                context.hud.update_step(step_num, StepStatus.FAILED, error=str(exc))
            _log_action_record({
                "plan": plan.get("understood"),
                "status": "exception",
                "step": step_num,
                "tool": tool_name,
                "error": str(exc),
            })
            fail_reply = f"Sorry, an error occurred during {tool_name}."
            return PlanExecutionResult(
                success=False,
                reply=fail_reply,
                step_results=step_results,
                failed_step_index=idx,
                error_message=str(exc),
            )

    # All steps completed and verified!
    final_reply = plan.get("reply") or ""
    # If the answer tool was executed, prefer its output if plan reply is empty or generic
    for step_log in step_results:
        if step_log.get("tool") == "answer" and step_log.get("message"):
            if not final_reply or final_reply.lower() in ("done.", "done", "executed.", "executed successfully."):
                final_reply = step_log["message"]
                break

    if not final_reply:
        final_reply = "Done."

    print(f"\nMXB> {final_reply}\n", flush=True)
    if context.hud and hasattr(context.hud, "set_reply"):
        context.hud.set_reply(final_reply)
    context.say(final_reply)

    _log_action_record({
        "plan": plan.get("understood"),
        "status": "success",
        "total_steps": len(steps),
        "reply": final_reply,
    })

    return PlanExecutionResult(
        success=True,
        reply=final_reply,
        step_results=step_results,
        detail=overall_detail,
        already_printed=True,
    )

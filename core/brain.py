"""Central coordinator (Brain) for MXB: AI Planner, Validator, Executor, and Fast Router."""

from __future__ import annotations

from typing import Any, Callable

import config
from core.context_builder import build_planner_context
from core.executor import PlanExecutionResult, execute_plan
from core.planner import LLMClient, Planner
from core.router import Router
from core.validator import PlanValidationResult, validate_plan
from memory.store import Memory
from safety.logger import log_action
from safety.permissions import PermissionTier
from skills import load_all_skills
from skills.base import RiskTier, SkillContext, SkillResult, ToolExecutionContext

MAX_CONVERSATION_TURNS = 24
MAX_RECENT_ACTIONS = 30
MAX_REPLAN_ATTEMPTS = 2


class Brain:
    """The central executive brain coordinates AI planning, deterministic validation,
    risk gating, execution, and fallback routing.
    """

    def __init__(
        self,
        memory: Memory | None = None,
        router: Router | None = None,
        speaker: Any | None = None,
        confirm_callback: Callable[[str], bool] | None = None,
        planner: Planner | None = None,
        dry_run: bool = False,
        hud: Any | None = None,
    ) -> None:
        self.memory: Memory = memory or Memory()
        self.speaker = speaker
        self.confirm_callback = confirm_callback
        self.dry_run = dry_run
        self.planner: Planner = planner or Planner()
        self.hud = hud
        self._llm_fallback_announced: bool = False

        # Load legacy skills for fast regex router fallback
        if router is None:
            all_skills = load_all_skills()
            self.legacy_router = Router(skills=all_skills)
        else:
            self.legacy_router = router

        # Recent conversational and execution history
        self.conversation_history: list[dict[str, str]] = []
        self.recent_actions: list[dict[str, Any]] = []

    def process(self, raw_input: str) -> SkillResult:
        """Process a natural language user command through AI Planner -> Validator -> Risk Gate -> Executor.

        If the LLM is unreachable or disabled, seamlessly falls back to the fast regex router.
        """
        text = raw_input.strip()
        if not text:
            reply = "I didn't catch that."
            if self.speaker and hasattr(self.speaker, "say") and not config.SILENT_MODE:
                self.speaker.say(reply)
            return SkillResult(reply=reply, success=False, tier=PermissionTier.READ_ONLY)

        # Apply known phrase corrections from memory
        corrected = self.memory.get_correction(text)
        if corrected:
            log_action("applied_correction", {"original": text, "corrected": corrected})
            text = corrected

        log_action("process_input", {"text": text, "dry_run": self.dry_run})

        if self.hud and hasattr(self.hud, "set_transcript"):
            from hud.state import HUDState
            if hasattr(self.hud, "set_detail"):
                self.hud.set_detail("")
            self.hud.set_transcript(text)
            self.hud.set_state(HUDState.THINKING)

        # Step 1: Build context for planner
        context_data = build_planner_context(
            memory=self.memory,
            conversation_history=self.conversation_history,
            recent_actions=self.recent_actions,
        )

        # Step 2: Attempt AI Planning
        plan = self.planner.plan(text, context_data)

        # Step 3: Handle LLM Unreachability / Fallback
        if plan is None:
            if not self._llm_fallback_announced:
                notice = "LLM planner unavailable, using fast router."
                print(f"[Notice] {notice}")
                if self.speaker and hasattr(self.speaker, "say") and not config.SILENT_MODE:
                    self.speaker.say(notice)
                self._llm_fallback_announced = True

            legacy_context = SkillContext(
                memory=self.memory,
                speaker=self.speaker,
                confirm_callback=self.confirm_callback,
            )
            legacy_result = self.legacy_router.route(text, legacy_context)

            # Record bounded turn and fallback action history
            self.conversation_history.append({"user": text, "assistant": legacy_result.reply})
            if len(self.conversation_history) > MAX_CONVERSATION_TURNS:
                self.conversation_history = self.conversation_history[-MAX_CONVERSATION_TURNS:]

            self.recent_actions.append({
                "request": text,
                "tool": "legacy_route",
                "args": {},
                "success": legacy_result.success,
            })
            if len(self.recent_actions) > MAX_RECENT_ACTIONS:
                self.recent_actions = self.recent_actions[-MAX_RECENT_ACTIONS:]

            if self.hud and hasattr(self.hud, "set_reply"):
                from hud.state import HUDState
                self.hud.set_reply(legacy_result.reply)
                legacy_detail = legacy_result.data.get("detail") if isinstance(legacy_result.data, dict) else None
                if legacy_detail and hasattr(self.hud, "set_detail"):
                    self.hud.set_detail(legacy_detail)
                self.hud.set_state(HUDState.SPEAKING)
            if self.speaker and hasattr(self.speaker, "say") and not config.SILENT_MODE:
                self.speaker.say(config.format_for_speech(legacy_result.reply))
            return legacy_result

        # Step 4: Validate proposed plan through deterministic risk gate
        custom_folders = self.memory.data.get("favourite_folders", {})
        custom_whitelist = set(self.memory.get_app_whitelist())
        val_result: PlanValidationResult = validate_plan(
            plan,
            custom_folders=custom_folders,
            custom_whitelist=custom_whitelist,
        )

        if not val_result.is_valid:
            error_details = "; ".join(val_result.errors)
            reject_msg = f"Plan rejected for safety: {error_details}"
            print(f"❌ {reject_msg}")
            log_action("plan_rejected", {"plan": plan, "errors": val_result.errors})
            if self.hud and hasattr(self.hud, "set_reply"):
                from hud.state import HUDState
                self.hud.set_reply("I cannot perform that request safely.")
                self.hud.set_state(HUDState.SPEAKING)
            if self.speaker and hasattr(self.speaker, "say") and not config.SILENT_MODE:
                self.speaker.say(config.format_for_speech("I cannot perform that request safely."))
            return SkillResult(reply=reject_msg, success=False, tier=PermissionTier.ASK_FIRST)

        # Step 5: Execute plan with per-step verification
        def _check_abort() -> bool:
            try:
                import keyboard as kb
                return kb.is_pressed(config.KILL_SWITCH_KEY)
            except Exception:
                return False

        tool_ctx = ToolExecutionContext(
            memory=self.memory,
            speaker=self.speaker,
            confirm_callback=self.confirm_callback,
            is_abort_requested=_check_abort,
            dry_run=self.dry_run,
            recent_actions=self.recent_actions,
            hud=self.hud,
        )

        exec_result: PlanExecutionResult = execute_plan(val_result, tool_ctx)

        # Bounded automatic recovery (max 2 replans) on step/verification failure
        replan_attempt = 0
        while (
            not exec_result.success
            and not exec_result.aborted
            and exec_result.error_message != "User denied confirmation"
            and not self.dry_run
            and hasattr(self.planner, "replan")
            and replan_attempt < MAX_REPLAN_ATTEMPTS
        ):
            if _check_abort():
                exec_result.aborted = True
                exec_result.reply = "Stopped."
                exec_result.error_message = "Aborted before replan."
                break
            replan_attempt += 1
            recovery_context = build_planner_context(
                memory=self.memory,
                conversation_history=self.conversation_history,
                recent_actions=self.recent_actions,
            )
            replan_dict = self.planner.replan(
                transcript=text,
                failed_plan=plan,
                failed_step_index=exec_result.failed_step_index,
                error_message=exec_result.error_message or exec_result.reply,
                step_results=exec_result.step_results,
                context_data=recovery_context,
                attempt=replan_attempt,
            )
            if not replan_dict or not isinstance(replan_dict, dict):
                break

            replan_val = validate_plan(
                replan_dict,
                custom_folders=custom_folders,
                custom_whitelist=custom_whitelist,
            )
            if not replan_val.is_valid:
                log_action("replan_rejected", {"attempt": replan_attempt, "errors": replan_val.errors})
                break

            plan = replan_dict
            val_result = replan_val
            replan_ctx = ToolExecutionContext(
                memory=self.memory,
                speaker=self.speaker,
                confirm_callback=self.confirm_callback,
                is_abort_requested=_check_abort,
                dry_run=self.dry_run,
                recent_actions=self.recent_actions,
                hud=self.hud,
            )
            exec_result = execute_plan(val_result, replan_ctx)

        # Ensure failure details are spoken aloud once after retries are exhausted
        if (
            not exec_result.success
            and not exec_result.aborted
            and exec_result.error_message != "User denied confirmation"
            and not self.dry_run
            and self.speaker
            and hasattr(self.speaker, "say")
            and not config.SILENT_MODE
        ):
            self.speaker.say(config.format_for_speech(exec_result.reply))

        # Step 6: Update bounded conversation and per-step action history
        self.conversation_history.append({"user": text, "assistant": exec_result.reply})
        if len(self.conversation_history) > MAX_CONVERSATION_TURNS:
            self.conversation_history = self.conversation_history[-MAX_CONVERSATION_TURNS:]

        self.recent_actions.append({
            "request": text,
            "understood": plan.get("understood"),
            "success": exec_result.success,
            "steps_count": len(plan.get("steps", [])),
        })

        for idx, s in enumerate(plan.get("steps", [])):
            step_ok = (
                exec_result.step_results[idx].get("success", False)
                if idx < len(exec_result.step_results)
                else False
            )
            self.recent_actions.append({
                "tool": s.get("tool"),
                "args": s.get("args", {}),
                "success": step_ok,
            })

        if len(self.recent_actions) > MAX_RECENT_ACTIONS:
            self.recent_actions = self.recent_actions[-MAX_RECENT_ACTIONS:]

        if self.hud and hasattr(self.hud, "set_reply"):
            from hud.state import HUDState
            self.hud.set_reply(exec_result.reply)
            if exec_result.detail:
                self.hud.set_detail(exec_result.detail)
            self.hud.set_state(HUDState.SPEAKING)

        data_res: dict[str, Any] = {}
        if exec_result.detail:
            data_res["detail"] = exec_result.detail
        if getattr(exec_result, "already_printed", False):
            data_res["already_printed"] = True

        if val_result.overall_risk in (RiskTier.ASK, RiskTier.BLOCKED):
            result_tier = PermissionTier.ASK_FIRST
        elif not plan.get("steps"):
            result_tier = PermissionTier.READ_ONLY
        else:
            result_tier = PermissionTier.SAFE_ACTION

        return SkillResult(
            reply=exec_result.reply,
            success=exec_result.success,
            tier=result_tier,
            data=data_res,
        )

"""Plan Validator and Risk Gate for MXB (pure Python, deterministic validation).

Enforces schema correctness, path containment inside allowed roots,
step limits (<=8), loop rejection, and permission tier gating (SAFE / ASK / BLOCKED).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
from typing import Any

import config
from safety.path_validator import validate_and_resolve_path
from safety.permissions import check_app_allowed
from skills import get_all_tools, load_all_skills
from skills.base import RiskTier, Tool
from skills.tool_press_keys import SAFE_KEYS_ALLOWLIST

# Forbidden tool patterns that must always be BLOCKED
BLOCKED_TOOL_NAMES = {
    "cmd", "powershell", "shell", "run_command", "bash",
    "edit_registry", "registry", "install_software", "install_app",
    "send_email", "send_message", "format_drive",
}


@dataclass
class PlanValidationResult:
    """Outcome of plan validation."""

    is_valid: bool
    overall_risk: RiskTier
    errors: list[str] = field(default_factory=list)
    human_steps: list[str] = field(default_factory=list)
    ask_summary: str | None = None
    sanitized_plan: dict[str, Any] = field(default_factory=dict)


def _validate_arg_schema(args: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    """Validate argument types, enum constraints, and required fields against JSON Schema."""
    errors: list[str] = []
    if not isinstance(args, dict):
        return ["Field 'args' must be a dictionary."]

    required = schema.get("required", [])
    for req in required:
        if req not in args or args[req] is None:
            errors.append(f"Missing required argument: '{req}'")
        elif isinstance(args[req], str) and (
            args[req] == "" or (req not in {"content", "text"} and not args[req].strip())
        ):
            errors.append(f"Missing required argument: '{req}'")

    properties = schema.get("properties", {})
    for k, v in args.items():
        if k in properties:
            prop_schema = properties[k]
            expected_type = prop_schema.get("type")
            if expected_type == "string" and not isinstance(v, str):
                errors.append(f"Argument '{k}' must be a string, got {type(v).__name__}")
            elif expected_type in ("integer", "number") and (isinstance(v, bool) or not isinstance(v, (int, float))):
                errors.append(f"Argument '{k}' must be a number, got {type(v).__name__}")
            elif expected_type == "boolean" and not isinstance(v, bool):
                errors.append(f"Argument '{k}' must be a boolean, got {type(v).__name__}")
            elif expected_type == "array" and not isinstance(v, list):
                errors.append(f"Argument '{k}' must be a list, got {type(v).__name__}")
            elif expected_type == "object" and not isinstance(v, dict):
                errors.append(f"Argument '{k}' must be a dict, got {type(v).__name__}")

            allowed_enum = prop_schema.get("enum")
            if allowed_enum is not None:
                val_to_check = v.lower() if isinstance(v, str) else v
                if val_to_check not in allowed_enum:
                    errors.append(f"Argument '{k}' has invalid value '{v}'; expected one of {allowed_enum}")
    return errors


def validate_plan(
    plan: dict[str, Any],
    custom_folders: dict[str, str] | None = None,
    custom_whitelist: set[str] | None = None,
) -> PlanValidationResult:
    """Validate and gate an AI-generated plan.

    Args:
        plan: Raw plan dictionary parsed from LLM output.
        custom_folders: Approved user folder mappings.
        custom_whitelist: Approved application names.

    Returns:
        PlanValidationResult with validity, risk tier, errors, and human steps.
    """
    # Ensure tools are loaded
    load_all_skills()
    available_tools = get_all_tools()
    errors: list[str] = []

    # 1. Structure checks
    if not isinstance(plan, dict):
        return PlanValidationResult(
            is_valid=False,
            overall_risk=RiskTier.BLOCKED,
            errors=["Plan root must be a JSON object."],
        )

    raw_confidence = plan.get("confidence", 0.0)
    try:
        if isinstance(raw_confidence, bool):
            raise TypeError("confidence cannot be boolean")
        confidence = float(raw_confidence)
        if not math.isfinite(confidence) or not (0.0 <= confidence <= 1.0):
            errors.append(f"Field 'confidence' must be finite within [0.0, 1.0], got {raw_confidence!r}.")
    except (ValueError, TypeError):
        errors.append(f"Field 'confidence' must be numeric, got {raw_confidence!r}.")
        confidence = 0.0

    clarify = plan.get("clarify")
    if clarify is not None and not isinstance(clarify, str):
        errors.append(f"Field 'clarify' must be a string or null, got {type(clarify).__name__}.")
    steps = plan.get("steps", [])

    # If clarifying question is asked, no steps are required
    if isinstance(clarify, str) and clarify.strip() and not steps:
        return PlanValidationResult(
            is_valid=len(errors) == 0,
            overall_risk=RiskTier.SAFE if len(errors) == 0 else RiskTier.BLOCKED,
            errors=errors,
            human_steps=["Ask clarifying question"],
            sanitized_plan=plan,
        )

    if not isinstance(steps, list):
        errors.append("Field 'steps' must be a list.")
        return PlanValidationResult(is_valid=False, overall_risk=RiskTier.BLOCKED, errors=errors)

    # 2. Maximum step limit (<=8)
    if len(steps) > 8:
        errors.append(f"Plan exceeds maximum limit of 8 steps (got {len(steps)}).")

    # 3. Validate step dictionary structure and detect consecutive duplicate loops
    last_step_repr = None
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"Step {idx + 1} must be a JSON object, got {type(step).__name__}.")
            return PlanValidationResult(is_valid=False, overall_risk=RiskTier.BLOCKED, errors=errors)
        raw_tool = step.get("tool")
        if not isinstance(raw_tool, str) or not raw_tool.strip():
            errors.append(f"Step {idx + 1} 'tool' must be a non-empty string.")
            continue
        raw_args = step.get("args", {})
        if not isinstance(raw_args, dict):
            errors.append(f"Step {idx + 1} 'args' must be a JSON object, got {type(raw_args).__name__}.")
            return PlanValidationResult(is_valid=False, overall_risk=RiskTier.BLOCKED, errors=errors)
        current_repr = (raw_tool.strip(), json.dumps(raw_args, sort_keys=True, default=str))
        if current_repr == last_step_repr:
            errors.append(f"Rejected loop: Step {idx + 1} is identical to Step {idx}.")
        last_step_repr = current_repr

    # 4. Validate each step against tool registry and security constraints
    overall_risk = RiskTier.SAFE
    human_steps: list[str] = []
    ask_reasons: list[str] = []

    for idx, step in enumerate(steps):
        step_num = idx + 1
        tool_name = (step.get("tool") or "").strip() if isinstance(step.get("tool"), str) else ""
        if not tool_name:
            continue
        args = step.get("args", {})

        # Blocked tools check
        if tool_name.lower() in BLOCKED_TOOL_NAMES:
            errors.append(f"Step {step_num}: Tool '{tool_name}' is permanently BLOCKED.")
            overall_risk = RiskTier.BLOCKED
            continue

        if tool_name not in available_tools:
            errors.append(f"Step {step_num}: Unknown tool '{tool_name}'.")
            continue

        tool = available_tools[tool_name]
        step_risk = tool.risk_tier

        # Schema validation
        schema_errs = _validate_arg_schema(args, tool.args_schema)
        for serr in schema_errs:
            errors.append(f"Step {step_num} ({tool_name}): {serr}")

        # Path validation for file-related tools
        path_keys = ["filepath", "source_path", "destination_path", "dirpath"]
        for pkey in path_keys:
            if pkey in args and args[pkey]:
                valid, resolved, perr = validate_and_resolve_path(args[pkey], custom_folders)
                if not valid or not resolved:
                    errors.append(f"Step {step_num} ({tool_name}): {perr}")
                else:
                    # Specific risk checks for files
                    if tool_name == "write_file" and resolved.exists():
                        step_risk = RiskTier.ASK
                        ask_reasons.append(f"overwrite existing file '{resolved.name}' in {resolved.parent.name}")

        # Open App whitelist risk escalation
        if tool_name == "open_app":
            app_req = args.get("app_name", "")
            allowed, _ = check_app_allowed(app_req, custom_whitelist=custom_whitelist)
            if not allowed:
                step_risk = RiskTier.ASK
                ask_reasons.append(f"add unlisted app '{app_req}' to whitelist and launch it")

        # Key press allowlist check
        if tool_name == "press_keys":
            keys = args.get("keys", "").strip().lower()
            if keys not in SAFE_KEYS_ALLOWLIST:
                step_risk = RiskTier.ASK
                ask_reasons.append(f"send non-standard shortcut '{keys}'")

        if tool_name in ("delete_file", "move_or_rename_file"):
            step_risk = RiskTier.ASK
            if tool_name == "delete_file":
                ask_reasons.append(f"send '{args.get('filepath', '')}' to Recycle Bin")
            else:
                ask_reasons.append(f"move '{args.get('source_path', '')}' to '{args.get('destination_path', '')}'")

        if tool_name == "set_address_term":
            step_risk = RiskTier.ASK
            new_term = args.get("address_term", "").strip() if isinstance(args.get("address_term"), str) else ""
            if not config.is_valid_name_phrase(new_term):
                errors.append(f"Step {step_num} (set_address_term): '{new_term}' is not a valid 1-2 word name phrase.")
            ask_reasons.append(f"call you '{new_term}' from now on")

        if tool_name == "look_at_screen":
            from skills.tool_look_at_screen import is_screen_capture_approved_for_session
            if is_screen_capture_approved_for_session():
                step_risk = RiskTier.SAFE
            else:
                step_risk = RiskTier.ASK
                ask_reasons.append("take a screenshot and send it to the AI to read it")

        # Escalate overall risk tier
        if step_risk == RiskTier.BLOCKED:
            overall_risk = RiskTier.BLOCKED
        elif step_risk == RiskTier.ASK and overall_risk != RiskTier.BLOCKED:
            overall_risk = RiskTier.ASK

        # Generate human-readable step description
        human_steps.append(_format_human_step(step_num, tool_name, args))

    # Compose single spoken summary if ASK tier
    ask_summary = None
    if overall_risk == RiskTier.ASK and ask_reasons:
        ask_summary = f"I'll {'; and '.join(ask_reasons)}. Go ahead?"

    is_valid = len(errors) == 0 and overall_risk != RiskTier.BLOCKED
    return PlanValidationResult(
        is_valid=is_valid,
        overall_risk=overall_risk,
        errors=errors,
        human_steps=human_steps,
        ask_summary=ask_summary,
        sanitized_plan=plan,
    )


def _format_human_step(step_num: int, tool_name: str, args: dict[str, Any]) -> str:
    """Format a tool invocation into a clear, natural English summary."""
    if tool_name == "open_app":
        return f"{step_num}. Open application: {args.get('app_name', '')}"
    if tool_name == "type_text":
        txt = args.get("text", "")
        preview = f'"{txt[:40]}..."' if len(txt) > 40 else f'"{txt}"'
        return f"{step_num}. Type text into {args.get('expected_app', 'active window')}: {preview}"
    if tool_name == "press_keys":
        return f"{step_num}. Press keyboard shortcut: {args.get('keys', '')}"
    if tool_name == "write_file":
        return f"{step_num}. Write file: {args.get('filepath', '')}"
    if tool_name == "read_file":
        return f"{step_num}. Read file: {args.get('filepath', '')}"
    if tool_name == "delete_file":
        return f"{step_num}. Send to Recycle Bin: {args.get('filepath', '')}"
    if tool_name == "move_or_rename_file":
        return f"{step_num}. Move {args.get('source_path', '')} -> {args.get('destination_path', '')}"
    if tool_name == "web_search":
        return f"{step_num}. Search the web for: \"{args.get('query', '')}\""
    if tool_name == "open_url":
        return f"{step_num}. Open website: {args.get('url', '')}"
    if tool_name == "get_datetime":
        return f"{step_num}. Check datetime ({args.get('query_type', 'date')})"
    if tool_name == "set_timer":
        return f"{step_num}. Set timer for {args.get('duration', '')} {args.get('unit', 'minute')}(s)"
    if tool_name == "set_reminder":
        return f"{step_num}. Set reminder in {args.get('minutes', 5)} min: \"{args.get('message', '')}\""
    if tool_name == "clipboard_set":
        return f"{step_num}. Copy text to clipboard"
    if tool_name == "clipboard_get":
        return f"{step_num}. Read text from clipboard"
    if tool_name == "list_dir":
        return f"{step_num}. List directory: {args.get('dirpath', '') or 'Documents'}"
    if tool_name == "focus_window":
        return f"{step_num}. Focus window matching: {args.get('window_title', '')}"
    if tool_name == "get_active_window":
        return f"{step_num}. Check active window title and process"
    if tool_name == "remember":
        return f"{step_num}. Remember '{args.get('key', '')}'"
    if tool_name == "forget":
        return f"{step_num}. Forget '{args.get('key', '')}'"
    if tool_name == "save_macro":
        return f"{step_num}. Save macro '{args.get('name', '')}'"
    if tool_name == "run_macro":
        return f"{step_num}. Run macro '{args.get('name', '')}'"
    if tool_name == "set_address_term":
        return f"{step_num}. Address user as '{args.get('address_term', '')}'"
    if tool_name == "answer":
        return f"{step_num}. Answer user question"
    if tool_name == "ask_user":
        return f"{step_num}. Ask user: \"{args.get('question', '')}\""
    if tool_name == "look_at_screen":
        return f"{step_num}. Inspect screen: \"{args.get('question', 'What is on screen?')}\""
    if tool_name == "system_status":
        return f"{step_num}. Check system status ({args.get('metric', 'all')})"
    if tool_name == "recall_memories":
        return f"{step_num}. Recall stored memories"
    return f"{step_num}. Run {tool_name} with {args}"

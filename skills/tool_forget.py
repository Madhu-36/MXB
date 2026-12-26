"""Tool: Remove stored facts, corrections, macros, folders, or whitelisted apps."""

from __future__ import annotations

from contextlib import nullcontext
import re
from typing import Any

from skills.base import (
    RiskTier,
    SkillContext,
    SkillResult,
    ToolExecutionContext,
    ToolResult,
    register_skill,
    register_tool,
)

_VALID_SCOPES = frozenset({"all", "fact", "correction", "macro", "folder", "app"})


def _delete_ci_dict_key(store: dict[str, Any], target_key: str) -> bool:
    """Remove matching key (exact or case-insensitive) from dict; return True if removed."""
    if not isinstance(store, dict):
        return False
    if target_key in store:
        del store[target_key]
        return True
    matches = [k for k in list(store.keys()) if str(k).strip().lower() == target_key]
    for k in matches:
        del store[k]
    return bool(matches)


@register_tool(
    name="forget",
    description="Remove a stored fact, correction, macro, folder alias, or whitelisted app from persistent memory.",
    args_schema={
        "type": "object",
        "properties": {
            "key": {"type": "string", "description": "Subject, phrase, macro, folder label, or app name to forget"},
            "scope": {
                "type": "string",
                "description": "Target category: all, fact, correction, macro, folder, or app (default: all)",
                "default": "all",
            },
        },
        "required": ["key"],
    },
    risk_tier=RiskTier.SAFE,
)
def forget(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    key = str(args.get("key") or "").strip().lower()
    scope = str(args.get("scope") or "all").strip().lower()

    if not key:
        return ToolResult(success=False, error="Empty key", message="Please specify what you want me to forget.")
    if scope not in _VALID_SCOPES:
        return ToolResult(
            success=False,
            error=f"Invalid scope: {scope}",
            message=f"Unsupported scope '{scope}'. Use all, fact, correction, macro, folder, or app.",
        )

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would forget '{key}' (scope={scope})")

    removed_from: list[str] = []
    lock = getattr(context.memory, "_lock", None)
    guard = lock if lock is not None else nullcontext()

    # Release _lock before context.memory.save() because Memory._lock is a non-reentrant Lock.
    with guard:
        data = context.memory.data
        if scope in ("all", "fact") and _delete_ci_dict_key(data.get("facts", {}), key):
            removed_from.append("facts")
        if scope in ("all", "correction") and _delete_ci_dict_key(data.get("corrections", {}), key):
            removed_from.append("corrections")
        if scope in ("all", "macro") and _delete_ci_dict_key(data.get("macros", {}), key):
            removed_from.append("macros")
        if scope in ("all", "folder") and _delete_ci_dict_key(data.get("favourite_folders", {}), key):
            removed_from.append("favourite folders")
        if scope in ("all", "app"):
            whitelist = data.get("app_whitelist", [])
            if isinstance(whitelist, list):
                filtered = [a for a in whitelist if str(a).strip().lower() != key]
                if len(filtered) != len(whitelist):
                    data["app_whitelist"] = filtered
                    removed_from.append("app whitelist")

    if removed_from:
        context.memory.save()
        joined = ", ".join(removed_from)
        return ToolResult(
            success=True,
            output={"key": key, "removed_from": removed_from},
            message=f"Forgot '{key}' from {joined}.",
        )
    return ToolResult(success=True, message=f"No memory found for '{key}'.")


@register_skill(
    patterns=[r"^(?:please\s+)?forget(?:\s+(?:that|about))?\s+(.+)$"],
    description="Forget a saved fact, correction, macro, folder alias, or allowed app",
    name="forget_memory",
)
def handle_forget_skill(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Legacy regex fast-path forwarding to the forget tool."""
    key = (match.group(1) or "").strip().rstrip(".!?").strip()
    tool_ctx = ToolExecutionContext(
        memory=context.memory,
        speaker=getattr(context, "speaker", None),
        confirm_callback=getattr(context, "confirm_callback", None),
        dry_run=bool(getattr(context, "dry_run", False)),
    )
    res = forget({"key": key}, tool_ctx)
    return SkillResult(reply=res.message, success=res.success)

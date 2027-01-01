"""Tool: Store a user preference, fact, or correction in persistent memory."""

from __future__ import annotations

import re
from typing import Any

from memory.store import is_sensitive_secret
from safety.permissions import PermissionTier
from skills.base import (
    RiskTier,
    SkillContext,
    SkillResult,
    ToolExecutionContext,
    ToolResult,
    register_skill,
    register_tool,
)

MAX_MEMORY_KEY_CHARS = 120
MAX_MEMORY_VALUE_CHARS = 500
_VALID_CATEGORIES = frozenset({"preference", "fact", "correction"})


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
    raw_key = args.get("key", "")
    raw_val = args.get("value", "")
    if not isinstance(raw_key, str) or not isinstance(raw_val, str):
        return ToolResult(success=False, error="Key and value must be strings.")

    key = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_key).strip().lower()
    val = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_val).strip()
    cat = str(args.get("category") or "preference").strip().lower()

    if not key or not val:
        return ToolResult(success=False, error="Both memory key and value are required.")
    if cat not in _VALID_CATEGORIES:
        return ToolResult(
            success=False,
            error=f"Invalid memory category: '{cat}'. Expected preference, fact, or correction.",
        )
    if len(key) > MAX_MEMORY_KEY_CHARS:
        return ToolResult(
            success=False,
            error=f"Memory key exceeds maximum length ({MAX_MEMORY_KEY_CHARS} chars).",
        )
    if len(val) > MAX_MEMORY_VALUE_CHARS:
        return ToolResult(
            success=False,
            error=f"Memory value exceeds maximum length ({MAX_MEMORY_VALUE_CHARS} chars).",
        )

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


@register_skill(
    patterns=[r"^(?:please\s+)?remember\s+(?:that\s+)?(.+?)\s+(?:is|are|=)\s+(.+)$"],
    description="Remember a non-sensitive fact or preference ('remember that favorite color is blue')",
    tier=PermissionTier.SAFE_ACTION,
    name="remember_fact",
)
def handle_remember_skill(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Legacy regex fast-path forwarding to remember tool with secret protection."""
    key = (match.group(1) or "").strip()
    val = (match.group(2) or "").strip().rstrip(".!?").strip()
    tool_ctx = ToolExecutionContext(
        memory=context.memory,
        speaker=getattr(context, "speaker", None),
        confirm_callback=getattr(context, "confirm_callback", None),
    )
    res = remember({"key": key, "value": val, "category": "fact"}, tool_ctx)
    return SkillResult(reply=res.message or res.error or "", success=res.success, tier=PermissionTier.SAFE_ACTION)

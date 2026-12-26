"""Base abstractions, risk tiers, and registration for MXB tools and skills."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from memory.store import Memory
from safety.permissions import PermissionTier


# ---------------------------------------------------------------------------
# Risk Tiers for LLM Planner Tools
# ---------------------------------------------------------------------------

class RiskTier(str, Enum):
    """Execution risk classification for tool operations."""

    SAFE = "SAFE"        # Runs automatically (read-only, new files, whitelisted apps)
    ASK = "ASK"          # Requires explicit user confirmation before executing
    BLOCKED = "BLOCKED"  # Forbidden by policy; executor will reject immediately


@dataclass
class ToolResult:
    """Execution output from a tool."""

    success: bool
    output: Any = None
    message: str = ""
    error: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolExecutionContext:
    """Context passed to tool execution and verification handlers."""

    memory: Memory
    speaker: Any | None = None
    confirm_callback: Callable[[str], bool] | None = None
    is_abort_requested: Callable[[], bool] | None = None
    dry_run: bool = False
    recent_actions: list[dict[str, Any]] = field(default_factory=list)
    hud: Any | None = None
    plan_confirmed: bool = False
    _macro_depth: int = 0

    def say(self, text: str) -> None:
        """Helper to speak through the speaker if available, formatted phonetically."""
        import config
        if getattr(config, "SILENT_MODE", False):
            return
        if self.speaker and hasattr(self.speaker, "say"):
            spoken = config.format_for_speech(text)
            self.speaker.say(spoken)


@dataclass
class Tool:
    """Executable capability exposed to the LLM Planner."""

    name: str
    description: str
    args_schema: dict[str, Any]
    risk_tier: RiskTier
    execute: Callable[[dict[str, Any], ToolExecutionContext], ToolResult]
    verify: Callable[[dict[str, Any], ToolResult, ToolExecutionContext], bool]


# Global tool registry for LLM planner
TOOL_REGISTRY: dict[str, Tool] = {}


def register_tool(
    name: str,
    description: str,
    args_schema: dict[str, Any],
    risk_tier: RiskTier = RiskTier.SAFE,
    verify_fn: Callable[[dict[str, Any], ToolResult, ToolExecutionContext], bool] | None = None,
):
    """Decorator to register a tool with the global tool registry."""

    def default_verify(args: dict[str, Any], result: ToolResult, ctx: ToolExecutionContext) -> bool:
        return result.success

    def decorator(execute_fn: Callable[[dict[str, Any], ToolExecutionContext], ToolResult]):
        tool_obj = Tool(
            name=name,
            description=description,
            args_schema=args_schema,
            risk_tier=risk_tier,
            execute=execute_fn,
            verify=verify_fn or default_verify,
        )
        TOOL_REGISTRY[name] = tool_obj
        return execute_fn

    return decorator


def get_all_tools() -> dict[str, Tool]:
    """Retrieve all loaded tools in the registry."""
    return dict(TOOL_REGISTRY)


def get_tool_schemas() -> list[dict[str, Any]]:
    """Return JSON schema definitions for all registered tools."""
    schemas = []
    for tool in TOOL_REGISTRY.values():
        schemas.append({
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.args_schema,
            "risk_tier": tool.risk_tier.value,
        })
    return schemas


# ---------------------------------------------------------------------------
# Backward Compatibility for Legacy Regex Skills
# ---------------------------------------------------------------------------

@dataclass
class SkillContext:
    """Execution context supplied to regex skills during legacy invocation."""

    memory: Memory
    speaker: Any | None = None
    confirm_callback: Callable[[str], bool] | None = None

    def say(self, text: str) -> None:
        import config
        if getattr(config, "SILENT_MODE", False):
            return
        if self.speaker and hasattr(self.speaker, "say"):
            self.speaker.say(config.format_for_speech(text))


@dataclass
class SkillResult:
    """Standardized response from a legacy regex skill handler."""

    reply: str
    success: bool = True
    tier: PermissionTier = PermissionTier.READ_ONLY
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Skill:
    """Represents an active, registered regex skill."""

    name: str
    description: str
    patterns: list[re.Pattern[str]]
    tier: PermissionTier
    handler: Callable[[re.Match[str], SkillContext], SkillResult | str]


SKILL_REGISTRY: list[Skill] = []


def safe_match_group(match: re.Match[str], index: int = 1, default: str = "") -> str:
    """Safely extract and strip a regex capture group without raising IndexError."""
    try:
        value = match.group(index)
    except IndexError:
        return default
    return (value or default).strip()


def register_skill(
    patterns: list[str] | str,
    description: str = "",
    tier: PermissionTier = PermissionTier.READ_ONLY,
    name: str | None = None,
):
    """Decorator for regex-based fast path skills."""
    pattern_list = [patterns] if isinstance(patterns, str) else list(patterns)
    if not pattern_list:
        raise ValueError("Skill must define at least one regex pattern.")

    compiled_patterns: list[re.Pattern[str]] = []
    for raw_pattern in pattern_list:
        if not isinstance(raw_pattern, str) or not raw_pattern.strip():
            raise ValueError("Skill regex pattern cannot be empty or whitespace.")
        try:
            compiled_patterns.append(re.compile(raw_pattern, re.IGNORECASE))
        except re.error as exc:
            raise ValueError(f"Invalid regex pattern {raw_pattern!r} for skill '{name or '<unnamed>'}': {exc}") from exc

    def decorator(func: Callable[[re.Match[str], SkillContext], SkillResult | str]):
        skill_name = name or func.__name__
        skill_obj = Skill(
            name=skill_name,
            description=description,
            patterns=compiled_patterns,
            tier=tier,
            handler=func,
        )
        SKILL_REGISTRY[:] = [existing for existing in SKILL_REGISTRY if existing.name != skill_name]
        SKILL_REGISTRY.append(skill_obj)
        return func

    return decorator


def get_all_skills() -> list[Skill]:
    """Retrieve all loaded legacy skills."""
    return list(SKILL_REGISTRY)

"""Skill: List available skills and usage commands."""

from __future__ import annotations

import re

from safety.permissions import PermissionTier
from skills.base import SKILL_REGISTRY, SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        r"^(?:help|what can you do|commands|what do you know)$",
    ],
    description="List all available skills and commands",
    tier=PermissionTier.READ_ONLY,
    name="show_help",
)
def show_help(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Return a summary of all loaded skills."""
    lines = ["Here's what I can do:"]
    for s in SKILL_REGISTRY:
        if s.description:
            lines.append(f"  • {s.description}")
    summary = "\n".join(lines)
    return SkillResult(
        reply=summary,
        success=True,
        tier=PermissionTier.READ_ONLY,
    )

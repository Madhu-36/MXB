"""Skill: Report basic system platform information."""

from __future__ import annotations

import platform
import re

from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        r"^(?:system\s+info|os\s+info|what\s+system\s+is\s+this)$",
    ],
    description="Report operating system and platform information",
    tier=PermissionTier.READ_ONLY,
    name="system_info",
)
def system_info(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Return OS version and machine platform."""
    sys_str = f"Running on {platform.system()} {platform.release()} ({platform.machine()})."
    return SkillResult(
        reply=sys_str,
        success=True,
        tier=PermissionTier.READ_ONLY,
    )

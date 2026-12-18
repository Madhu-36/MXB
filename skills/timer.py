"""Skill: Set countdown timers with spoken alert on completion."""

from __future__ import annotations

import re

from core.scheduler import schedule_event
from safety.logger import log_action
from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        r"(?:set\s+(?:a\s+)?timer|remind me)\s+(?:for\s+)?(\d+)\s*(second|minute|min|hour|hr)s?",
    ],
    description="Set a countdown timer (e.g., 'set a timer for 5 minutes')",
    tier=PermissionTier.SAFE_ACTION,
    name="set_timer",
)
def set_timer(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Set a background countdown timer that alerts the user when done."""
    amount = int(match.group(1))
    unit = match.group(2).lower()

    multipliers = {
        "second": 1,
        "minute": 60,
        "min": 60,
        "hour": 3600,
        "hr": 3600,
    }
    seconds = amount * multipliers.get(unit, 1)
    if amount <= 0:
        return SkillResult(
            reply="Timer duration must be greater than zero.",
            success=False,
            tier=PermissionTier.SAFE_ACTION,
        )
    if seconds > 86400:
        return SkillResult(
            reply="Timer duration cannot exceed 24 hours.",
            success=False,
            tier=PermissionTier.SAFE_ACTION,
        )

    alert_msg = f"Timer complete for {amount} {unit}{'s' if amount != 1 else ''}."
    schedule_event(
        kind="timer",
        delay_seconds=seconds,
        alert_text=alert_msg,
        on_fire=context.say,
    )

    log_action("timer_scheduled", {"seconds": seconds, "amount": amount, "unit": unit})
    plural = "s" if amount != 1 else ""
    return SkillResult(
        reply=f"Timer set for {amount} {unit}{plural}.",
        success=True,
        tier=PermissionTier.SAFE_ACTION,
        data={"seconds": seconds},
    )

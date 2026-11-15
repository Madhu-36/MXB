"""Skill: Announce current local time, date, day of week, tomorrow's date, and relative dates."""

from __future__ import annotations

import datetime
import re

from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill

WEEKDAYS: dict[str, int] = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


@register_skill(
    patterns=[
        r"(?:what\s+time\s+is\s+it|current\s+time|time\s+now)",
    ],
    description="Tell the current time",
    tier=PermissionTier.READ_ONLY,
    name="tell_time",
)
def tell_time(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Return the current local time."""
    now_str = datetime.datetime.now().strftime("%I:%M %p")
    return SkillResult(
        reply=f"It's {now_str}.",
        success=True,
        tier=PermissionTier.READ_ONLY,
    )


@register_skill(
    patterns=[
        r"^(?:what\s+day\s+is\s+it|what\s+day\s+is\s+today)$",
    ],
    description="Tell today's day of the week (e.g., 'what day is it')",
    tier=PermissionTier.READ_ONLY,
    name="tell_day",
)
def tell_day(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Return today's day of the week."""
    day_str = datetime.datetime.now().strftime("%A")
    return SkillResult(
        reply=f"Today is {day_str}.",
        success=True,
        tier=PermissionTier.READ_ONLY,
    )


@register_skill(
    patterns=[
        r"^(?:what(?:'s| is)\s+(?:the\s+)?date\s+next\s+(\w+)|date\s+next\s+(\w+))$",
    ],
    description="Tell the date for a future weekday (e.g., 'what's the date next Friday')",
    tier=PermissionTier.READ_ONLY,
    name="tell_relative_date",
)
def tell_relative_date(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Calculate and return the date of the next occurrence of a given weekday."""
    day_query = (match.group(1) or match.group(2) or "").strip().lower()
    target_idx = WEEKDAYS.get(day_query)
    if target_idx is None:
        return SkillResult(
            reply=f"Sorry, I don't recognize '{day_query}' as a day of the week.",
            success=False,
            tier=PermissionTier.READ_ONLY,
        )

    today = datetime.date.today()
    days_ahead = (target_idx - today.weekday()) % 7
    if days_ahead <= 0:
        days_ahead += 7

    target_date = today + datetime.timedelta(days=days_ahead)
    formatted = target_date.strftime("%B %d, %Y")
    day_name = day_query.capitalize()
    return SkillResult(
        reply=f"Next {day_name} is {formatted}.",
        success=True,
        tier=PermissionTier.READ_ONLY,
    )


@register_skill(
    patterns=[
        r"^(?:what(?:'s| is)\s+tomorrow(?:'s)?\s+date|tomorrow(?:'s)?\s+date|what\s+date\s+is\s+tomorrow)$",
    ],
    description="Tell tomorrow's date (e.g., 'what is tomorrow's date')",
    tier=PermissionTier.READ_ONLY,
    name="tell_tomorrow_date",
)
def tell_tomorrow_date(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Return tomorrow's date."""
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    date_str = tomorrow.strftime("%A, %B %d, %Y")
    return SkillResult(
        reply=f"Tomorrow is {date_str}.",
        success=True,
        tier=PermissionTier.READ_ONLY,
    )


@register_skill(
    patterns=[
        r"(?:what(?:'s| is)\s+(?:the\s+|today(?:'s)?\s+)?date|today(?:'s)?\s+date|date\s+today)",
    ],
    description="Tell today's date (e.g. 'what\\'s the date', 'what is today\\'s date')",
    tier=PermissionTier.READ_ONLY,
    name="tell_date",
)
def tell_date(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Return today's full date."""
    date_str = datetime.datetime.now().strftime("%A, %B %d, %Y")
    return SkillResult(
        reply=f"Today is {date_str}.",
        success=True,
        tier=PermissionTier.READ_ONLY,
    )

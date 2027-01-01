"""Skill: Handle user identity and address term queries."""

from __future__ import annotations

import re

import config
from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        r"^(?:what\s+(?:should\s+i\s+call\s+you|is\s+your\s+name)|who\s+are\s+you)\b",
    ],
    description="Explain how to address MXB and ask what to call the user",
    tier=PermissionTier.READ_ONLY,
    name="ask_assistant_name",
)
def ask_assistant_name(match: re.Match[str], context: SkillContext) -> SkillResult:
    addr = context.memory.get_address_term() if hasattr(context.memory, "get_address_term") else config.ADDRESS_TERM
    reply = f"You can call me {config.ASSISTANT_NAME}, and I address you as {addr}. What should I call you if you'd like to change it?"
    return SkillResult(reply=reply, success=True, tier=PermissionTier.READ_ONLY)


@register_skill(
    patterns=[
        r"^(?:what\s+(?:do\s+you\s+call\s+me|should\s+you\s+call\s+me)|what\s+is\s+my\s+name)\b",
    ],
    description="Report current user address term and name",
    tier=PermissionTier.READ_ONLY,
    name="ask_user_name",
)
def ask_user_name(match: re.Match[str], context: SkillContext) -> SkillResult:
    addr = context.memory.get_address_term() if hasattr(context.memory, "get_address_term") else config.ADDRESS_TERM
    user_name = context.memory.get_user_name() if hasattr(context.memory, "get_user_name") else config.USER_NAME
    reply = f"I address you as {addr}, though your full name is {user_name}."
    return SkillResult(reply=reply, success=True, tier=PermissionTier.READ_ONLY)


@register_skill(
    patterns=[
        r"^(?:(?:please\s+)?call\s+me|address\s+me\s+as)\s+(.+)$",
    ],
    description="Update the address term MXB calls the user with voice confirmation",
    tier=PermissionTier.ASK_FIRST,
    name="set_user_call_name",
)
def set_user_call_name(match: re.Match[str], context: SkillContext) -> SkillResult:
    raw_name = match.group(1).strip().strip(".'\"")

    # 1. Reject loose matches, multi-word phrases (>2 words), or colloquial phrases
    if not config.is_valid_name_phrase(raw_name):
        return SkillResult(
            reply="I didn't catch a valid name to call you.",
            success=False,
            tier=PermissionTier.READ_ONLY,
        )

    formatted_name = " ".join(w.capitalize() for w in raw_name.split())
    current_term = (
        context.memory.get_address_term()
        if hasattr(context.memory, "get_address_term")
        else config.ADDRESS_TERM
    )

    # 2. Voice confirmation prompt before saving
    prompt = f"You'd like me to call you {formatted_name} from now on. Is that right?"
    confirmed = False
    if context.confirm_callback:
        confirmed = bool(context.confirm_callback(prompt))

    # Anything unclear counts as no
    if not confirmed:
        return SkillResult(
            reply=f"Alright, I'll continue addressing you as {current_term}.",
            success=False,
            tier=PermissionTier.READ_ONLY,
        )

    # 3. Approved: save to memory and confirm including the new name
    spoken = "Em" if formatted_name.upper() == "M" else formatted_name
    if hasattr(context.memory, "set_address_term"):
        context.memory.set_address_term(formatted_name, spoken=spoken)
    else:
        config.ADDRESS_TERM = formatted_name
        config.ADDRESS_TERM_SPOKEN = spoken

    reply = f"Understood. I'll call you {formatted_name} from now on."
    return SkillResult(reply=reply, success=True, tier=PermissionTier.SAFE_ACTION)

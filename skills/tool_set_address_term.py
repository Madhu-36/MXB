"""Tool: Update what name or term MXB calls the user, persisting to memory."""

from __future__ import annotations

from typing import Any

import config
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="set_address_term",
    description="Update the name or term MXB calls the user on screen and in speech (e.g. 'M', 'Madhu', 'Sam').",
    args_schema={
        "type": "object",
        "properties": {
            "address_term": {
                "type": "string",
                "description": "Name or term (1-2 words) to address the user by (e.g. 'Sam', 'M')",
            },
            "spoken_term": {
                "type": "string",
                "description": "Optional phonetic pronunciation for speech (e.g. 'Em' for 'M')",
            },
        },
        "required": ["address_term"],
    },
    risk_tier=RiskTier.ASK,
)
def set_address_term(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    term = args.get("address_term", "").strip()
    spoken = args.get("spoken_term", "").strip() or term

    # 1. Validate 1-2 words and not a disallowed colloquial phrase
    if not config.is_valid_name_phrase(term):
        return ToolResult(
            success=False,
            message=f"'{term}' is not a valid 1-2 word name.",
            error="Invalid address term",
        )

    formatted_name = " ".join(w.capitalize() for w in term.split())
    current_term = (
        context.memory.get_address_term()
        if hasattr(context.memory, "get_address_term")
        else config.ADDRESS_TERM
    )

    # 2. Voice confirmation prompt before saving (unless already confirmed at plan level)
    prompt = f"You'd like me to call you {formatted_name} from now on. Is that right?"
    confirmed = False
    if getattr(context, "plan_confirmed", False):
        confirmed = True
    elif context.confirm_callback:
        confirmed = bool(context.confirm_callback(prompt))

    # Anything unclear counts as no
    if not confirmed:
        return ToolResult(
            success=False,
            message=f"Alright, I'll continue addressing you as {current_term}.",
            error="Confirmation denied or unclear",
        )

    if context.dry_run:
        return ToolResult(
            success=True,
            message=f"Understood. I'll call you {formatted_name} from now on.",
        )

    context.memory.set_address_term(formatted_name, spoken=spoken)
    return ToolResult(
        success=True,
        message=f"Understood. I'll call you {formatted_name} from now on.",
        data={"address_term": formatted_name, "spoken_term": spoken},
    )

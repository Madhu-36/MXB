"""Tool: Provide a direct conversational answer for general knowledge queries."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="answer",
    description=(
        "Deliver a concise spoken answer (under 2 short sentences) to a question. "
        "Optionally provide longer in-depth information in 'detail' to display on the HUD screen."
    ),
    args_schema={
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Short spoken reply under 2 sentences without markdown or filler.",
            },
            "detail": {
                "type": "string",
                "description": "Optional in-depth technical explanation or details to show on the HUD screen.",
            },
        },
        "required": ["text"],
    },
    risk_tier=RiskTier.SAFE,
)
def answer(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    text = str(args.get("text") or "").strip()
    detail = str(args.get("detail") or "").strip()

    if not text:
        return ToolResult(
            success=False,
            error="Answer text is required.",
            message="I don't have an answer ready for that.",
        )

    data: dict[str, Any] = {}
    if detail:
        data["detail"] = detail
    if context.dry_run:
        data["dry_run"] = True

    return ToolResult(
        success=True,
        output=text,
        message=text,
        data=data,
    )

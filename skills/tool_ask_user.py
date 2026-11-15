"""Tool: Ask user one clarifying question when details are missing or ambiguous."""

from __future__ import annotations

from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="ask_user",
    description="Ask a single short clarifying question and wait for user response.",
    args_schema={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "The concise question to ask"},
        },
        "required": ["question"],
    },
    risk_tier=RiskTier.SAFE,
)
def ask_user(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    question = args.get("question", "").strip()
    return ToolResult(success=True, output=question, message=question)

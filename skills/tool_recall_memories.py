"""Tool & Skill: Summarize stored memories, preferences, approved apps, and macros."""

from __future__ import annotations

import re
from typing import Any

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


def _format_memory_summary(data: dict[str, Any], topic: str = "") -> tuple[str, str]:
    """Build (concise_reply, detailed_listing) from Memory.data."""
    facts: dict[str, Any] = data.get("facts", {})
    corrections: dict[str, Any] = data.get("corrections", {})
    folders: dict[str, Any] = data.get("favourite_folders", {})
    whitelist: list[str] = data.get("app_whitelist", [])
    macros: dict[str, Any] = data.get("macros", {})

    clean_topic = topic.strip().lower()
    if clean_topic:
        matched_facts = {k: v for k, v in facts.items() if clean_topic in k.lower() or clean_topic in str(v).lower()}
        if matched_facts:
            pairs = [f"{k}: {v}" for k, v in matched_facts.items()]
            return f"About {clean_topic}: {'; '.join(pairs[:3])}.", "\n".join(f"- {p}" for p in pairs)
        return f"Nothing remembered about '{clean_topic}'.", ""

    lines: list[str] = []
    if facts:
        lines.append("Facts & Preferences:")
        lines.extend(f"  • {k}: {v}" for k, v in list(facts.items())[:15])
    if corrections:
        lines.append("Speech Corrections:")
        lines.extend(f"  • '{k}' -> '{v}'" for k, v in list(corrections.items())[:10])
    if folders:
        lines.append("Approved Folders:")
        lines.extend(f"  • {k}: {v}" for k, v in folders.items())
    if whitelist:
        lines.append(f"Approved Custom Apps: {', '.join(whitelist)}")
    if macros:
        lines.append(f"Saved Macros: {', '.join(macros.keys())}")

    total = len(facts) + len(corrections) + len(folders) + len(whitelist) + len(macros)
    if total == 0:
        return "I haven't saved any custom memories yet.", ""

    short = (
        f"I remember {len(facts)} facts, {len(folders)} custom folders, "
        f"{len(whitelist)} extra apps, and {len(macros)} macros."
    )
    return short, "\n".join(lines)


@register_tool(
    name="recall_memories",
    description="Retrieve what MXB remembers (facts, preferences, favourite folders, approved apps, and macros).",
    args_schema={
        "type": "object",
        "properties": {
            "topic": {
                "type": "string",
                "description": "Optional keyword/topic filter (e.g. 'dog', 'work')",
                "default": "",
            },
        },
    },
    risk_tier=RiskTier.SAFE,
)
def recall_memories(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    topic = args.get("topic", "").strip()
    short, detail = _format_memory_summary(context.memory.data, topic=topic)
    res_data: dict[str, Any] = {}
    if detail:
        res_data["detail"] = detail
    return ToolResult(success=True, output=detail or short, message=short, data=res_data)


@register_skill(
    patterns=[
        r"^(?:what\s+do\s+you\s+remember|what\s+did\s+i\s+ask\s+you\s+to\s+remember|show\s+(?:my\s+)?memories|list\s+memories)(?:\s+about\s+(.+))?[\?\.]?$",
    ],
    description="Show saved memories, facts, preferences, and macros ('what do you remember?')",
    tier=PermissionTier.READ_ONLY,
    name="what_do_you_remember",
)
def what_do_you_remember(match: re.Match[str], context: SkillContext) -> SkillResult:
    topic = match.group(1) if match.lastindex and match.group(1) else ""
    short, detail = _format_memory_summary(context.memory.data, topic=topic)
    res_data: dict[str, Any] = {"detail": detail} if detail else {}
    return SkillResult(reply=short, success=True, tier=PermissionTier.READ_ONLY, data=res_data)

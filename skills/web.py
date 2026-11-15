"""Skill: Web search using default browser."""

from __future__ import annotations

import re
import urllib.parse
import webbrowser

from safety.logger import log_action
from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        r"^(?:search|google|look up|find)\s+(?:for\s+)?(.+)$",
    ],
    description="Search the web (e.g., 'search for python docs')",
    tier=PermissionTier.READ_ONLY,
    name="web_search",
)
def web_search(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Open a web search query in the user's default browser."""
    query = match.group(1).strip()
    encoded = urllib.parse.quote_plus(query)
    url = f"https://www.google.com/search?q={encoded}"

    try:
        webbrowser.open(url)
        log_action("web_search", {"query": query, "url": url})
        return SkillResult(
            reply=f"Searching the web for {query}.",
            success=True,
            tier=PermissionTier.READ_ONLY,
            data={"query": query, "url": url},
        )
    except Exception as exc:
        log_action("web_search_error", {"query": query, "error": str(exc)})
        return SkillResult(
            reply=f"Failed to open browser search: {exc}",
            success=False,
            tier=PermissionTier.READ_ONLY,
        )

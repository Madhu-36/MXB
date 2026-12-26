"""Tool: Search the web via default browser."""

from __future__ import annotations

import re
import urllib.parse
import webbrowser
from typing import Any

from safety.logger import log_action
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool

MAX_SEARCH_QUERY_CHARS = 500


@register_tool(
    name="web_search",
    description="Search the web using the default browser.",
    args_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query text"},
        },
        "required": ["query"],
    },
    risk_tier=RiskTier.SAFE,
)
def web_search(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_query = str(args.get("query") or "")
    query = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_query).strip()
    if not query:
        return ToolResult(success=False, error="Search query is required.")
    if len(query) > MAX_SEARCH_QUERY_CHARS:
        return ToolResult(
            success=False,
            error="Search query is too long",
            message=f"Search query exceeds {MAX_SEARCH_QUERY_CHARS} characters.",
        )

    url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
    if context.dry_run:
        return ToolResult(success=True, output=url, message=f"[Dry-Run] Would search web for '{query}'")

    try:
        webbrowser.open(url)
        log_action("web_search", {"query": query, "url": url})
        return ToolResult(success=True, output=url, message=f"Searching the web for '{query}'.")
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to open search: {exc}")

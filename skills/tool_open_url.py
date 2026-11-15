"""Tool: Open an HTTP or HTTPS URL in the default browser."""

from __future__ import annotations

import webbrowser
from typing import Any

from safety.logger import log_action
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="open_url",
    description="Open an http or https URL in the default web browser.",
    args_schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Web URL to open (must begin with http:// or https://)"},
        },
        "required": ["url"],
    },
    risk_tier=RiskTier.SAFE,
)
def open_url(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    url = args.get("url", "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return ToolResult(
            success=False,
            error="Security restriction: only http:// and https:// URLs are allowed.",
            message="Cannot open non-web URL schemes.",
        )

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would open URL: {url}")

    try:
        webbrowser.open(url)
        log_action("open_url", {"url": url})
        return ToolResult(success=True, message=f"Opened URL in browser.")
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to open URL: {exc}")

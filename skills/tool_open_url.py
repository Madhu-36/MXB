"""Tool: Open an HTTP or HTTPS URL in the default browser."""

from __future__ import annotations

import urllib.parse
import webbrowser
from typing import Any

from safety.logger import log_action
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool

MAX_URL_LENGTH = 2048


def _validate_web_url(url: str) -> tuple[bool, str, str]:
    """Validate an http/https URL for length, scheme, control chars, and hostname."""
    if not url:
        return False, "URL is required.", "Please provide a URL to open."
    if len(url) > MAX_URL_LENGTH:
        return False, "URL exceeds maximum allowed length.", "That URL is too long to open safely."

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        return (
            False,
            "Security restriction: only http:// and https:// URLs are allowed.",
            "Cannot open non-web URL schemes.",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in url):
        return False, "Invalid characters in URL.", "Cannot open URLs containing spaces or control characters."
    if not parsed.netloc or not parsed.hostname:
        return False, "Invalid web URL: missing host.", "That web address is missing a valid host name."
    return True, "", ""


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
    url = str(args.get("url") or "").strip()
    valid, err, msg = _validate_web_url(url)
    if not valid:
        return ToolResult(success=False, error=err, message=msg)

    if context.dry_run:
        return ToolResult(success=True, output=url, message=f"[Dry-Run] Would open URL: {url}")

    try:
        webbrowser.open(url)
        log_action("open_url", {"url": url})
        return ToolResult(success=True, output=url, message="Opened URL in browser.")
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to open URL: {exc}")

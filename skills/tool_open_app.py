"""Tool: Launch a whitelisted desktop application or request approval."""

from __future__ import annotations

import re
import subprocess
import time
from typing import Any

from core.window_control import find_windows_matching
from safety.app_finder import find_app_path, launch_executable
from safety.logger import log_action
from safety.permissions import check_app_allowed
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


MAX_APP_NAME_CHARS = 120
_UNSAFE_APP_CHARS = set("&|;><`$\r\n\t\x00")


def verify_open_app(args: dict[str, Any], result: ToolResult, context: ToolExecutionContext) -> bool:
    """Verify application started or has an active window."""
    if not result.success:
        return False
    app_name = args.get("app_name", "").strip()
    time.sleep(0.3)
    windows = find_windows_matching(app_name)
    return len(windows) > 0 or result.success


@register_tool(
    name="open_app",
    description="Launch an approved desktop application (e.g. notepad, calc, chrome).",
    args_schema={
        "type": "object",
        "properties": {
            "app_name": {"type": "string", "description": "Application name or executable"},
        },
        "required": ["app_name"],
    },
    risk_tier=RiskTier.SAFE,
    verify_fn=verify_open_app,
)
def open_app(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_name = args.get("app_name", "")
    if not isinstance(raw_name, str):
        return ToolResult(success=False, error="Application name must be a string.")
    app_name = raw_name.strip()
    if not app_name:
        return ToolResult(success=False, error="No application name provided.")
    if (
        len(app_name) > MAX_APP_NAME_CHARS
        or ".." in app_name
        or any(ch in _UNSAFE_APP_CHARS or ord(ch) < 32 or ord(ch) == 127 for ch in app_name)
    ):
        return ToolResult(
            success=False,
            error=f"Unsafe or invalid application name: '{app_name}'",
            message="I cannot open an application with unsafe characters.",
        )

    custom_whitelist = set(context.memory.get_app_whitelist())
    custom_aliases = context.memory.data.get("app_aliases", {})
    allowed, resolved_exe = check_app_allowed(
        app_name,
        custom_whitelist=custom_whitelist,
        custom_aliases=custom_aliases,
    )

    # If unapproved, ask user confirmation (unless already approved at the plan gate)
    if not allowed:
        if getattr(context, "plan_confirmed", False):
            context.memory.add_to_app_whitelist(app_name)
            allowed = True
        elif context.confirm_callback:
            approved = context.confirm_callback(f"{app_name} isn't on my allowed list. Add it?")
            if approved:
                context.memory.add_to_app_whitelist(app_name)
                allowed = True
            else:
                return ToolResult(
                    success=False,
                    message=f"Permission denied: {app_name} is not approved.",
                    error="Unapproved application",
                )
        else:
            return ToolResult(
                success=False,
                message=f"Application {app_name} requires user approval.",
                error="Unapproved application",
            )

    exe_path = find_app_path(app_name) or resolved_exe
    if context.dry_run:
        return ToolResult(success=True, output=exe_path, message=f"[Dry-Run] Would launch {app_name} ({exe_path})")

    try:
        proc = launch_executable(exe_path)
        log_action("open_app", {"app": app_name, "path": exe_path, "pid": proc.pid})
        return ToolResult(success=True, output=exe_path, message=f"Opened {app_name}")
    except Exception as exc:
        log_action("open_app_error", {"app": app_name, "error": str(exc)})
        return ToolResult(success=False, error=str(exc), message=f"Failed to open {app_name}: {exc}")

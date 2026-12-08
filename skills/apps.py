"""Skill: Open whitelisted desktop applications with voice approval."""

from __future__ import annotations

import re
import subprocess

from safety.app_finder import find_app_path, launch_executable
from safety.logger import log_action
from safety.permissions import PermissionTier, check_app_allowed
from skills.base import SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        # Avoid matching compound typing/saving commands like "open notepad and type ..."
        r"^(?:open|launch|start|run)\s+(?!.*?\s+and\s+(?:type|enter|write|put|save))(.+)$",
    ],
    description="Open a whitelisted application (e.g., 'open notepad', 'open Chrome')",
    tier=PermissionTier.SAFE_ACTION,
    name="open_app",
)
def open_app(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Open an application if permitted by whitelist, or request approval."""
    app_query = match.group(1).strip()

    # Retrieve memory-based dynamic whitelist and aliases
    custom_whitelist = set(context.memory.get_app_whitelist())
    custom_aliases = context.memory.data.get("app_aliases", {})

    allowed, resolved_exe = check_app_allowed(
        app_query,
        custom_whitelist=custom_whitelist,
        custom_aliases=custom_aliases,
    )

    # If not on whitelist, prompt user for approval:
    # "Chrome isn't on my allowed list. Add it?"
    if not allowed:
        log_action("app_whitelist_challenge", {"app": app_query})
        approval_prompt = f"{app_query} isn't on my allowed list. Add it?"

        # If confirmation callback exists, ask user (via voice or CLI text)
        if context.confirm_callback:
            approved = context.confirm_callback(approval_prompt)
            if approved:
                context.memory.add_to_app_whitelist(app_query)
                allowed = True
            else:
                log_action("app_whitelist_rejected", {"app": app_query})
                return SkillResult(
                    reply=f"Alright, I did not add {app_query} to the allowed list.",
                    success=False,
                    tier=PermissionTier.ASK_FIRST,
                )
        else:
            return SkillResult(
                reply=f"Sorry, {app_query} is not in the whitelist. Please approve it first.",
                success=False,
                tier=PermissionTier.ASK_FIRST,
            )

    # Locate actual executable path
    executable_path = find_app_path(app_query) or resolved_exe

    try:
        launch_executable(executable_path)
        log_action("open_app", {"app": app_query, "path": executable_path})
        return SkillResult(
            reply=f"Opened {app_query}.",
            success=True,
            tier=PermissionTier.SAFE_ACTION,
            data={"executable": executable_path},
        )
    except Exception as exc:
        log_action("open_app_error", {"app": app_query, "error": str(exc)})
        return SkillResult(
            reply=f"Failed to open {app_query}: {exc}",
            success=False,
            tier=PermissionTier.SAFE_ACTION,
        )

"""Permission tiers, access control, and confirmation handling for MXB."""

from __future__ import annotations

from enum import Enum
from typing import Any, Callable

import config
from safety.logger import log_action


class PermissionTier(str, Enum):
    """Permission classification for MXB actions."""

    READ_ONLY = "read_only"      # e.g., what time is it, help, search (informational)
    SAFE_ACTION = "safe_action"  # e.g., create new note, set timer, open whitelisted app
    ASK_FIRST = "ask_first"      # e.g., delete file, overwrite file, raw shell command, send message


def check_app_allowed(
    app_query: str,
    custom_whitelist: set[str] | None = None,
    custom_aliases: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Check if an application is permitted by the whitelist.

    Args:
        app_query: Requested application name.
        custom_whitelist: Optional additional whitelist entries.
        custom_aliases: Optional dictionary of app name to executable mappings.

    Returns:
        tuple[bool, str]: (is_allowed, resolved_executable_name)
    """
    clean_name = app_query.strip().lower()
    aliases = dict(config.APP_ALIASES)
    if custom_aliases:
        aliases.update({k.lower(): v.lower() for k, v in custom_aliases.items()})

    resolved_exe = aliases.get(clean_name, clean_name)

    whitelist = set(config.APP_WHITELIST)
    if custom_whitelist:
        whitelist.update({item.lower() for item in custom_whitelist})

    is_allowed = clean_name in whitelist or resolved_exe in whitelist
    if not is_allowed:
        log_action("blocked_app", {"query": app_query, "resolved": resolved_exe})
    return is_allowed, resolved_exe


def requires_confirmation(tier: PermissionTier) -> bool:
    """Check if a tier requires explicit user confirmation before executing."""
    return tier == PermissionTier.ASK_FIRST

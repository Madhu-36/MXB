"""Safety subsystem for MXB: permission tiers, app whitelisting, and action logging."""

from __future__ import annotations

from safety.logger import log_action
from safety.permissions import PermissionTier, check_app_allowed, requires_confirmation

__all__ = [
    "PermissionTier",
    "check_app_allowed",
    "requires_confirmation",
    "log_action",
]

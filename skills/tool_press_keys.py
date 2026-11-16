"""Tool: Press keyboard shortcut or key combination."""

from __future__ import annotations

import time
from typing import Any

from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool

SAFE_KEYS_ALLOWLIST = {
    "ctrl+s", "ctrl+a", "ctrl+c", "ctrl+v", "ctrl+z",
    "enter", "tab", "esc", "backspace", "delete",
    "up", "down", "left", "right", "space",
}


@register_tool(
    name="press_keys",
    description="Send a keyboard shortcut or keypress (e.g. ctrl+s, enter, tab).",
    args_schema={
        "type": "object",
        "properties": {
            "keys": {"type": "string", "description": "Key or hotkey string to press"},
        },
        "required": ["keys"],
    },
    risk_tier=RiskTier.SAFE,
)
def press_keys(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    keys = args.get("keys", "").strip().lower()
    if not keys:
        return ToolResult(success=False, error="No keys specified.")

    # If keys are outside the safe allowlist, elevate to ASK
    if keys not in SAFE_KEYS_ALLOWLIST:
        if getattr(context, "plan_confirmed", False):
            pass  # Already confirmed at plan level
        elif context.confirm_callback:
            approved = context.confirm_callback(f"Press key shortcut '{keys}'?")
            if not approved:
                return ToolResult(success=False, message=f"User declined keypress '{keys}'.", error="Confirmation rejected")
        else:
            return ToolResult(success=False, error=f"Key combination '{keys}' requires user confirmation.")

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would press keys: {keys}")

    try:
        import keyboard
        time.sleep(0.1)
        keyboard.send(keys)
        time.sleep(0.1)
        return ToolResult(success=True, message=f"Pressed keys '{keys}'.")
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to press keys: {exc}")

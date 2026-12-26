"""Tool: List files and folders inside an allowed user directory."""

from __future__ import annotations

import os
from typing import Any

import config
from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


def _is_dir_safe(item: Any) -> bool:
    """Return True if directory entry is a directory, ignoring broken stat/links."""
    try:
        return bool(item.is_dir())
    except OSError:
        return False


@register_tool(
    name="list_dir",
    description="List files and subdirectories inside an allowed directory.",
    args_schema={
        "type": "object",
        "properties": {
            "dirpath": {"type": "string", "description": "Target folder path (defaults to Documents)", "default": ""},
        },
    },
    risk_tier=RiskTier.SAFE,
)
def list_dir(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_path = str(args.get("dirpath") or "").strip()
    if not raw_path:
        fav = context.memory.get_favourite_folder("documents")
        raw_path = str(fav) if fav else str(config.DEFAULT_SAVE_DIR)

    valid, target_path, err = validate_and_resolve_path(raw_path, context.memory.data.get("favourite_folders"))
    if not valid or not target_path:
        return ToolResult(success=False, error=err, message=err)

    if not target_path.exists() or not target_path.is_dir():
        return ToolResult(success=False, error="Directory does not exist", message=f"Directory '{target_path.name}' not found.")

    try:
        items = sorted(
            target_path.iterdir(),
            key=lambda item: (0 if _is_dir_safe(item) else 1, item.name.lower()),
        )
        entries = [
            f"{'[DIR] ' if _is_dir_safe(item) else '[FILE] '}{item.name}"
            for item in items
        ]
        preview_limit = 30
        shown = entries[:preview_limit]
        extra = len(entries) - len(shown)
        summary = f"Contents of {target_path.name} ({len(entries)} items):"
        if shown:
            summary += "\n" + "\n".join(shown)
        if extra > 0:
            summary += f"\n...and {extra} more items."
        return ToolResult(success=True, output=entries, message=summary)
    except PermissionError:
        return ToolResult(
            success=False,
            error="Permission denied",
            message=f"Permission denied listing '{target_path.name}'.",
        )
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Could not list directory: {exc}")

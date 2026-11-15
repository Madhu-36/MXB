"""Tool: List files and folders inside an allowed user directory."""

from __future__ import annotations

import os
from typing import Any

from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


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
    raw_path = args.get("dirpath", "").strip() or str(context.memory.get_favourite_folder("documents") or "")

    valid, target_path, err = validate_and_resolve_path(raw_path, context.memory.data.get("favourite_folders"))
    if not valid or not target_path:
        return ToolResult(success=False, error=err, message=err)

    if not target_path.exists() or not target_path.is_dir():
        return ToolResult(success=False, error="Directory does not exist", message=f"Directory '{target_path.name}' not found.")

    try:
        entries = []
        for item in target_path.iterdir():
            prefix = "[DIR] " if item.is_dir() else "[FILE] "
            entries.append(f"{prefix}{item.name}")
        summary = f"Contents of {target_path.name} ({len(entries)} items):\n" + "\n".join(entries[:30])
        return ToolResult(success=True, output=entries, message=summary)
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Could not list directory: {exc}")

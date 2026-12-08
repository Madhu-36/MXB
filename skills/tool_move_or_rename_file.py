"""Tool: Move or rename a file between allowed user directories."""

from __future__ import annotations

import shutil
from typing import Any

from safety.logger import log_action
from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


def verify_move(args: dict[str, Any], result: ToolResult, context: ToolExecutionContext) -> bool:
    if not result.success:
        return False
    if context.dry_run:
        return True
    custom = context.memory.data.get("favourite_folders")
    dest_str = args.get("destination_path", "")
    src_str = args.get("source_path", "")
    valid_dst, dest, _ = validate_and_resolve_path(dest_str, custom)
    valid_src, src, _ = validate_and_resolve_path(src_str, custom) if src_str else (False, None, "")
    if not (valid_dst and dest and dest.exists()):
        return False
    if valid_src and src and src != dest and src.exists():
        return False
    return True


@register_tool(
    name="move_or_rename_file",
    description="Move or rename a file within allowed user directories.",
    args_schema={
        "type": "object",
        "properties": {
            "source_path": {"type": "string", "description": "Existing file path to move/rename"},
            "destination_path": {"type": "string", "description": "New target file path"},
        },
        "required": ["source_path", "destination_path"],
    },
    risk_tier=RiskTier.ASK,
    verify_fn=verify_move,
)
def move_or_rename_file(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    src_raw = args.get("source_path", "")
    dst_raw = args.get("destination_path", "")

    custom = context.memory.data.get("favourite_folders")
    s_valid, src_path, s_err = validate_and_resolve_path(src_raw, custom)
    d_valid, dst_path, d_err = validate_and_resolve_path(dst_raw, custom)

    if not s_valid or not src_path:
        return ToolResult(success=False, error=s_err, message=s_err)
    if not d_valid or not dst_path:
        return ToolResult(success=False, error=d_err, message=d_err)

    if not src_path.exists():
        return ToolResult(success=False, error=f"Source file not found: {src_path.name}")

    if src_path == dst_path:
        return ToolResult(success=False, error="Source and destination paths are identical.")

    if dst_path.exists() and not getattr(context, "plan_confirmed", False):
        if context.confirm_callback:
            approved = context.confirm_callback(
                f"Destination '{dst_path.name}' already exists in {dst_path.parent.name}. Overwrite it?"
            )
            if not approved:
                return ToolResult(
                    success=False,
                    message=f"Cancelled. Did not overwrite {dst_path.name}.",
                    error="Destination overwrite denied",
                )
        else:
            return ToolResult(
                success=False,
                error=f"Destination '{dst_path.name}' already exists and requires overwrite confirmation.",
            )

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would move {src_path.name} to {dst_path.name}")

    try:
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_path), str(dst_path))
        log_action("move_file", {"from": str(src_path), "to": str(dst_path)})
        return ToolResult(success=True, message=f"Moved {src_path.name} to {dst_path.name}.")
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to move file: {exc}")

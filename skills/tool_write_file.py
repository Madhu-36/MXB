"""Tool: Write text directly to a file within allowed user directories."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from safety.logger import log_action
from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


def verify_write_file(args: dict[str, Any], result: ToolResult, context: ToolExecutionContext) -> bool:
    if not result.success:
        return False
    if context.dry_run:
        return True
    path_str = str(args.get("filepath") or "").strip()
    if not path_str:
        return False
    valid, resolved, _ = validate_and_resolve_path(path_str, context.memory.data.get("favourite_folders"))
    if not (valid and resolved and resolved.exists() and resolved.is_file()):
        return False
    content = args.get("content")
    if isinstance(content, str):
        try:
            return resolved.read_text(encoding="utf-8") == content
        except OSError:
            return False
    return True


@register_tool(
    name="write_file",
    description="Save text to a file inside allowed folders (Documents, Desktop, etc.).",
    args_schema={
        "type": "object",
        "properties": {
            "filepath": {"type": "string", "description": "Destination file path or filename"},
            "content": {"type": "string", "description": "Text content to write"},
        },
        "required": ["filepath", "content"],
    },
    risk_tier=RiskTier.SAFE,
    verify_fn=verify_write_file,
)
def write_file(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_path = args.get("filepath", "")
    content = args.get("content", "")

    if not isinstance(raw_path, str) or not raw_path.strip():
        return ToolResult(success=False, error="Destination file path is required.", message="Please specify a file path.")
    if not isinstance(content, str):
        return ToolResult(success=False, error="Content must be a string.", message="File content must be plain text.")

    custom_folders = context.memory.data.get("favourite_folders")
    valid, target_path, err = validate_and_resolve_path(raw_path, custom_folders)
    if not valid or not target_path:
        return ToolResult(success=False, error=err, message=err)

    # If file exists, this is an ASK tier action (overwrite confirmation)
    if target_path.exists():
        if getattr(context, "plan_confirmed", False):
            pass  # Already approved at plan level
        elif context.confirm_callback:
            approved = context.confirm_callback(
                f"File '{target_path.name}' already exists in {target_path.parent.name}. Overwrite it?"
            )
            if not approved:
                return ToolResult(
                    success=False,
                    message=f"Cancelled. Did not overwrite {target_path.name}.",
                    error="Overwrite denied",
                )
        else:
            return ToolResult(
                success=False,
                error=f"File '{target_path.name}' already exists and requires confirmation to overwrite.",
            )

    if context.dry_run:
        return ToolResult(
            success=True,
            output=str(target_path),
            message=f"[Dry-Run] Would write {len(content)} chars to {target_path}",
        )

    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(content, encoding="utf-8")
        log_action("write_file", {"path": str(target_path), "bytes": len(content)})
        return ToolResult(
            success=True,
            output=str(target_path),
            message=f"Saved {target_path.name} in {target_path.parent.name}.",
        )
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to write file: {exc}")

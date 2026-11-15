"""Tool: Read text contents from a file within allowed user directories."""

from __future__ import annotations

from typing import Any

from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


@register_tool(
    name="read_file",
    description="Read text contents of a file inside allowed folders (truncated for safety).",
    args_schema={
        "type": "object",
        "properties": {
            "filepath": {"type": "string", "description": "Path to the text file to read"},
            "max_chars": {"type": "integer", "description": "Maximum characters to read", "default": 2000},
        },
        "required": ["filepath"],
    },
    risk_tier=RiskTier.SAFE,
)
def read_file(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_path = args.get("filepath", "")
    max_chars = int(args.get("max_chars", 2000))

    valid, target_path, err = validate_and_resolve_path(raw_path, context.memory.data.get("favourite_folders"))
    if not valid or not target_path:
        return ToolResult(success=False, error=err, message=err)

    if not target_path.exists():
        return ToolResult(success=False, error=f"File not found: {target_path.name}", message=f"File '{target_path.name}' does not exist.")

    if not target_path.is_file():
        return ToolResult(success=False, error=f"Target is not a file: {target_path}", message=f"'{target_path.name}' is not a file.")

    try:
        content = target_path.read_text(encoding="utf-8", errors="replace")
        truncated = content[:max_chars]
        is_cut = len(content) > max_chars
        notice = f" [Truncated to {max_chars} chars]" if is_cut else ""
        return ToolResult(
            success=True,
            output=truncated,
            message=f"Read {len(truncated)} characters from {target_path.name}{notice}.",
        )
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to read file: {exc}")

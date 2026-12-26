"""Tool: Read text contents from a file within allowed user directories."""

from __future__ import annotations

from typing import Any

from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool


MAX_READ_CHARS = 20000
BINARY_SNIFF_BYTES = 4096


def _parse_max_chars(raw_value: Any, default: int = 2000) -> tuple[bool, int, str]:
    """Parse and clamp max_chars into [1, MAX_READ_CHARS]."""
    if raw_value is None:
        return True, default, ""
    if isinstance(raw_value, bool):
        return False, 0, "max_chars must be an integer."
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        return False, 0, "max_chars must be an integer."
    return True, max(1, min(parsed, MAX_READ_CHARS)), ""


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
    ok, max_chars, parse_err = _parse_max_chars(args.get("max_chars"))
    if not ok:
        return ToolResult(success=False, error="Invalid max_chars", message=parse_err)

    valid, target_path, err = validate_and_resolve_path(raw_path, context.memory.data.get("favourite_folders"))
    if not valid or not target_path:
        return ToolResult(success=False, error=err, message=err)

    if not target_path.exists():
        return ToolResult(success=False, error=f"File not found: {target_path.name}", message=f"File '{target_path.name}' does not exist.")

    if not target_path.is_file():
        return ToolResult(success=False, error=f"Target is not a file: {target_path}", message=f"'{target_path.name}' is not a file.")

    try:
        with open(target_path, "rb") as bf:
            sample = bf.read(BINARY_SNIFF_BYTES)

        is_utf16 = sample.startswith((b"\xff\xfe", b"\xfe\xff"))
        if b"\x00" in sample and not is_utf16:
            return ToolResult(
                success=False,
                error="Binary file cannot be read as text",
                message=f"'{target_path.name}' appears to be a binary file and cannot be read as text.",
            )

        encoding = "utf-16" if is_utf16 else "utf-8"
        with open(target_path, "r", encoding=encoding, errors="replace") as tf:
            chunk = tf.read(max_chars + 1)

        is_cut = len(chunk) > max_chars
        truncated = chunk[:max_chars]
        notice = f" [Truncated to {max_chars} chars]" if is_cut else ""
        return ToolResult(
            success=True,
            output=truncated,
            message=f"Read {len(truncated)} characters from {target_path.name}{notice}.",
        )
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Failed to read file: {exc}")

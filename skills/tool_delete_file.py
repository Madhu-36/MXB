"""Tool: Safely send a file to the Windows Recycle Bin (never permanently delete)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any

from safety.logger import log_action
from safety.path_validator import validate_and_resolve_path
from skills.base import RiskTier, ToolExecutionContext, ToolResult, register_tool

# Windows Shell Recycle Bin structure & flags
FO_DELETE = 3
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_SILENT = 0x0004
FOF_NOERRORUI = 0x0400


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _send_to_recycle_bin(path_str: str) -> bool:
    """Send target file to Windows Recycle Bin via shell32.SHFileOperationW."""
    # Windows expects double-null terminated string
    from_buffer = f"{path_str}\0\0"
    file_op = SHFILEOPSTRUCTW()
    file_op.hwnd = None
    file_op.wFunc = FO_DELETE
    file_op.pFrom = from_buffer
    file_op.pTo = None
    file_op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    file_op.fAnyOperationsAborted = False
    file_op.hNameMappings = None
    file_op.lpszProgressTitle = None

    ret = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(file_op))
    return ret == 0 and not file_op.fAnyOperationsAborted


def verify_delete(args: dict[str, Any], result: ToolResult, context: ToolExecutionContext) -> bool:
    if not result.success:
        return False
    if context.dry_run:
        return True
    path_str = args.get("filepath", "")
    valid, target_path, _ = validate_and_resolve_path(path_str, context.memory.data.get("favourite_folders"))
    return bool(valid and target_path and not target_path.exists())


@register_tool(
    name="delete_file",
    description="Safely send a file inside allowed folders to the Windows Recycle Bin.",
    args_schema={
        "type": "object",
        "properties": {
            "filepath": {"type": "string", "description": "Path to file to send to Recycle Bin"},
        },
        "required": ["filepath"],
    },
    risk_tier=RiskTier.ASK,
    verify_fn=verify_delete,
)
def delete_file(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    raw_path = args.get("filepath", "")

    valid, target_path, err = validate_and_resolve_path(raw_path, context.memory.data.get("favourite_folders"))
    if not valid or not target_path:
        return ToolResult(success=False, error=err, message=err)

    if not target_path.exists():
        return ToolResult(
            success=False,
            error=f"File not found: {target_path.name}",
            message=f"File '{target_path.name}' not found.",
        )

    if target_path.is_dir():
        return ToolResult(
            success=False,
            error=f"Refusing to delete directory: {target_path.name}",
            message=f"'{target_path.name}' is a folder. I only recycle individual files.",
        )

    if not target_path.is_file():
        return ToolResult(
            success=False,
            error=f"Target is not a regular file: {target_path.name}",
            message=f"'{target_path.name}' is not a regular file.",
        )

    if context.dry_run:
        return ToolResult(success=True, message=f"[Dry-Run] Would send {target_path.name} to Recycle Bin")

    try:
        success = _send_to_recycle_bin(str(target_path))
        if success and not target_path.exists():
            log_action("recycle_file", {"path": str(target_path)})
            return ToolResult(success=True, message=f"Moved {target_path.name} to the Recycle Bin.")
        return ToolResult(success=False, error="Recycle Bin operation aborted", message=f"Failed to recycle {target_path.name}")
    except Exception as exc:
        return ToolResult(success=False, error=str(exc), message=f"Error recycling file: {exc}")

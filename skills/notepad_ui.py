"""Skill: Interactive typing and GUI file saving for Notepad via Windows UI automation."""

from __future__ import annotations

import re
from pathlib import Path

import config
from core.window_control import (
    ensure_app_foreground,
    save_notepad_file,
    type_safely_into_foreground,
)
from safety.logger import log_action
from safety.path_validator import validate_and_resolve_path
from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill


def _resolve_save_path(filename: str, folder_name: str | None, context: SkillContext) -> tuple[Path | None, str]:
    """Resolve destination folder and filename into a validated Path object."""
    clean_fn = filename.strip()
    if not clean_fn.endswith(".txt") and "." not in clean_fn:
        clean_fn += ".txt"

    save_dir = config.DEFAULT_SAVE_DIR
    if folder_name:
        clean_folder = folder_name.strip().lower()
        fav = context.memory.get_favourite_folder(clean_folder)
        if fav:
            save_dir = Path(fav)
        elif clean_folder in ("documents", "doc", "docs"):
            save_dir = Path.home() / "Documents"
        elif clean_folder in ("desktop", "desk"):
            save_dir = Path.home() / "Desktop"
        elif clean_folder in ("downloads", "download"):
            save_dir = Path.home() / "Downloads"

    candidate = Path(clean_fn) if Path(clean_fn).is_absolute() else save_dir / clean_fn
    valid, resolved, err = validate_and_resolve_path(
        str(candidate),
        custom_folders=context.memory.data.get("favourite_folders"),
    )
    if not valid or not resolved:
        return None, err

    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved, ""


# 1. Composite: Open Notepad, Type Text, and Save As in one command
@register_skill(
    patterns=[
        r"(?:open\s+notepad\s+and\s+)?(?:type|enter|write|put)\s+(.+?)\s+(?:in|into)\s+notepad\s+and\s+save(?:\s+it|\s+file)?\s+as\s+(.+?)(?:\s+in\s+(.+))?$",
        r"open\s+notepad\s+and\s+(?:type|enter|write|put)\s+(.+?)\s+and\s+save(?:\s+it|\s+file)?\s+as\s+(.+?)(?:\s+in\s+(.+))?$",
    ],
    description="Type text into Notepad and save it to a folder in one step",
    tier=PermissionTier.SAFE_ACTION,
    name="notepad_type_and_save",
)
def notepad_type_and_save(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Open Notepad, type the given text, and save the file."""
    text_to_type = match.group(1).strip()
    filename = match.group(2).strip()
    folder_name = match.group(3) if match.lastindex >= 3 else None

    # Step 1: Ensure Notepad is foreground
    if not ensure_app_foreground("notepad"):
        return SkillResult(
            reply="Could not open or focus Notepad.",
            success=False,
            tier=PermissionTier.SAFE_ACTION,
        )

    # Step 2: Safely type into Notepad
    success, type_msg = type_safely_into_foreground(text_to_type, "notepad")
    if not success:
        return SkillResult(reply=type_msg, success=False, tier=PermissionTier.SAFE_ACTION)

    # Step 3: Save file
    target_path, path_err = _resolve_save_path(filename, folder_name, context)
    if not target_path:
        return SkillResult(reply=f"Invalid save path: {path_err}", success=False, tier=PermissionTier.ASK_FIRST)
    saved, save_msg = save_notepad_file(target_path, context.confirm_callback)

    if saved:
        return SkillResult(
            reply=f"Done, wrote note and saved {target_path.name} in {target_path.parent.name}.",
            success=True,
            tier=PermissionTier.SAFE_ACTION,
        )
    return SkillResult(reply=save_msg, success=False, tier=PermissionTier.SAFE_ACTION)


# 2. Type/Enter/Write/Put into Notepad
@register_skill(
    patterns=[
        r"^(?:open\s+notepad\s+and\s+)?(?:type|enter|write|put)\s+(.+?)\s+(?:in|into)\s+notepad$",
        r"^open\s+notepad\s+and\s+(?:type|enter|write|put)\s+(.+)$",
    ],
    description="Type keystrokes into Notepad (e.g. 'enter what is your name in notepad')",
    tier=PermissionTier.SAFE_ACTION,
    name="notepad_type",
)
def notepad_type(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Ensure Notepad is open and in foreground, then type the requested text."""
    text_to_type = match.group(1).strip()

    # Step 1: Ensure Notepad window is in foreground
    if not ensure_app_foreground("notepad"):
        return SkillResult(
            reply="Could not open or focus Notepad.",
            success=False,
            tier=PermissionTier.SAFE_ACTION,
        )

    # Step 2: Type keystrokes safely
    success, msg = type_safely_into_foreground(text_to_type, "notepad")
    if success:
        return SkillResult(
            reply=f'Typed "{text_to_type}" in Notepad.',
            success=True,
            tier=PermissionTier.SAFE_ACTION,
        )
    return SkillResult(reply=msg, success=False, tier=PermissionTier.SAFE_ACTION)


# 3. Save Notepad document ("save it as test in documents")
@register_skill(
    patterns=[
        r"^(?:save(?:\s+it|\s+file)?\s+as\s+(.+?)(?:\s+in\s+(.+))?)$",
        r"^(?:save\s+(?:it|the\s+file)\s+as\s+(.+))$",
    ],
    description="Save current Notepad document (e.g., 'save it as test in documents')",
    tier=PermissionTier.SAFE_ACTION,
    name="notepad_save",
)
def notepad_save(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Save active Notepad window via Ctrl+S, enter path, verify on disk."""
    filename = match.group(1).strip()
    folder_name = match.group(2) if match.lastindex >= 2 and match.group(2) else None

    target_path, path_err = _resolve_save_path(filename, folder_name, context)
    if not target_path:
        return SkillResult(reply=f"Invalid save path: {path_err}", success=False, tier=PermissionTier.ASK_FIRST)
    saved, save_msg = save_notepad_file(target_path, context.confirm_callback)

    return SkillResult(
        reply=save_msg,
        success=saved,
        tier=PermissionTier.SAFE_ACTION,
        data={"path": str(target_path)},
    )

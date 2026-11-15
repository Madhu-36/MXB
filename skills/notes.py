"""Skill: Create, write, and save text notes and documents."""

from __future__ import annotations

import re
from pathlib import Path

import config
from safety.logger import log_action
from safety.permissions import PermissionTier
from skills.base import SkillContext, SkillResult, register_skill


@register_skill(
    patterns=[
        r"(?:write|create|save)\s+(?:a\s+)?(?:note|file)\s+(?:called|named|as)\s+"
        r"(.+?)\s+(?:in\s+(.+?)\s+)?(?:with|containing|that says|saying)\s+(.+)",
    ],
    description="Write and save a note (e.g., 'write note called ideas with build MXB')",
    tier=PermissionTier.SAFE_ACTION,
    name="write_note",
)
def write_note(match: re.Match[str], context: SkillContext) -> SkillResult:
    """Save content to a text file in Documents or a target folder."""
    filename = match.group(1).strip()
    folder_spec = match.group(2)
    content = match.group(3).strip()

    # Determine destination folder (support memory favourite_folders)
    save_dir = config.DEFAULT_SAVE_DIR
    if folder_spec:
        clean_spec = folder_spec.strip().lower()
        fav_folder = context.memory.get_favourite_folder(clean_spec)
        if fav_folder:
            save_dir = Path(fav_folder)
        elif clean_spec in ("documents", "doc", "docs"):
            save_dir = config.DEFAULT_SAVE_DIR
        elif clean_spec in ("desktop", "desk"):
            save_dir = Path.home() / "Desktop"

    if not filename.endswith(".txt") and "." not in filename:
        filename += ".txt"

    filepath = save_dir / filename
    filepath.parent.mkdir(parents=True, exist_ok=True)

    # If the file already exists, overwriting is an ASK_FIRST action
    if filepath.exists() and context.confirm_callback:
        confirmed = context.confirm_callback(
            f"File '{filename}' already exists. Are you sure you want to overwrite it?"
        )
        if not confirmed:
            log_action("overwrite_cancelled", {"path": str(filepath)})
            return SkillResult(
                reply=f"Action cancelled. Did not overwrite {filename}.",
                success=False,
                tier=PermissionTier.ASK_FIRST,
            )

    try:
        filepath.write_text(content, encoding="utf-8")
        log_action("write_note", {"path": str(filepath), "bytes": len(content)})
        return SkillResult(
            reply=f"Done, saved {filename} in {save_dir.name}.",
            success=True,
            tier=PermissionTier.SAFE_ACTION,
            data={"path": str(filepath)},
        )
    except Exception as exc:
        log_action("write_note_error", {"path": str(filepath), "error": str(exc)})
        return SkillResult(
            reply=f"Failed to save note: {exc}",
            success=False,
            tier=PermissionTier.SAFE_ACTION,
        )

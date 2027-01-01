"""Path security validation and boundary enforcement for MXB.

Restricts file operations strictly to allowed user directory roots
(Documents, Desktop, Downloads, Pictures, MXB project root, and approved folders),
rejecting traversal attacks, alternate data streams, and unauthorized paths.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import config

WINDOWS_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
}


def get_allowed_roots(custom_folders: dict[str, str] | None = None) -> list[Path]:
    """Return all allowed root directory paths."""
    roots = list(config.ALLOWED_ROOTS)
    try:
        default_dir = Path(config.DEFAULT_SAVE_DIR).resolve()
        if default_dir not in [r.resolve() for r in roots]:
            roots.append(default_dir)
    except Exception:
        pass
    if custom_folders:
        for folder_path in custom_folders.values():
            try:
                p = Path(folder_path).resolve()
                if p.exists() and p.is_dir() and p not in roots:
                    roots.append(p)
            except Exception:
                pass
    return roots


def resolve_folder_alias(
    folder_spec: str | None,
    custom_folders: dict[str, str] | None = None,
) -> Path:
    """Resolve spoken folder labels (Documents, Desktop, Downloads, Pictures, custom aliases) to a Path."""
    default = Path(config.DEFAULT_SAVE_DIR)
    if not folder_spec or not str(folder_spec).strip():
        return default

    clean = str(folder_spec).strip().lower()
    if custom_folders:
        for k, v in custom_folders.items():
            if str(k).strip().lower() == clean and v:
                return Path(v)

    home = Path.home()
    aliases = {
        "documents": default,
        "doc": default,
        "docs": default,
        "desktop": home / "Desktop",
        "desk": home / "Desktop",
        "downloads": home / "Downloads",
        "download": home / "Downloads",
        "pictures": home / "Pictures",
        "picture": home / "Pictures",
        "pics": home / "Pictures",
        "photos": home / "Pictures",
    }
    return aliases.get(clean, default)


def validate_and_resolve_path(
    path_str: str,
    custom_folders: dict[str, str] | None = None,
    allow_relative_to_default: bool = True,
) -> tuple[bool, Path | None, str]:
    """Validate that a path string stays strictly within allowed roots.

    Args:
        path_str: User or model supplied path string.
        custom_folders: Optional user-approved folder dictionary from memory.
        allow_relative_to_default: If True, relative paths resolve in DEFAULT_SAVE_DIR.

    Returns:
        tuple[bool, Path | None, str]: (is_valid, resolved_path, error_reason)
    """
    clean = str(path_str or "").strip()
    if not clean:
        return False, None, "Path string is empty."
    if len(clean) > 1024:
        return False, None, "Path exceeds maximum safe length (1024 chars)."
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in clean):
        return False, None, f"Rejected path containing control characters: {clean!r}"

    # 1. Reject Alternate Data Streams (contains colon after drive letter)
    if ":" in clean[2:]:
        return False, None, f"Rejected path containing alternate data stream: {clean}"

    # 2. Reject directory traversal syntax
    parts = clean.replace("\\", "/").split("/")
    if ".." in parts:
        return False, None, f"Rejected path traversal with '..' sequence: {clean}"

    # 3. Check Windows reserved device names (CON, PRN, AUX, NUL, COM1, etc., even with space/dot tricks)
    for part in parts:
        stripped = part.rstrip(" .")
        name_only = stripped.split(".")[0].strip().lower()
        if name_only in WINDOWS_RESERVED_NAMES:
            return False, None, f"Rejected reserved Windows device name: {part}"
    if parts[-1] and parts[-1].endswith(".") and parts[-1] not in (".", ".."):
        return False, None, f"Rejected trailing dot in Windows filename: {parts[-1]}"

    # 4. Resolve known user-home shorthands (~/) and known folder prefixes (Desktop/..., Downloads/...)
    KNOWN_HOME_FOLDERS = {
        "desktop": "Desktop",
        "documents": "Documents",
        "downloads": "Downloads",
        "pictures": "Pictures",
    }
    normalized_rel = clean.replace("\\", "/")
    if clean == "~":
        target_path = Path.home().resolve()
    elif normalized_rel.startswith("~/"):
        rel_sub = normalized_rel[2:].lstrip("/")
        target_path = (Path.home() / rel_sub).resolve() if rel_sub else Path.home().resolve()
    else:
        target_path = Path(clean)
        if not target_path.is_absolute():
            first_seg = parts[0].lower()
            rest_parts = parts[1:]
            custom_lower = {k.lower(): v for k, v in custom_folders.items()} if custom_folders else {}
            if first_seg in custom_lower:
                base_dir = Path(custom_lower[first_seg])
                target_path = (base_dir / Path(*rest_parts)).resolve() if rest_parts else base_dir.resolve()
            elif allow_relative_to_default and first_seg in KNOWN_HOME_FOLDERS:
                base_dir = Path.home() / KNOWN_HOME_FOLDERS[first_seg]
                target_path = (base_dir / Path(*rest_parts)).resolve() if rest_parts else base_dir.resolve()
            elif allow_relative_to_default:
                target_path = (config.DEFAULT_SAVE_DIR / target_path).resolve()
            else:
                target_path = (config.PROJECT_DIR / target_path).resolve()
        else:
            target_path = target_path.resolve()

    # 5. Check against allowed root boundaries
    allowed_roots = get_allowed_roots(custom_folders)
    is_contained = False
    for root in allowed_roots:
        resolved_root = root.resolve()
        try:
            target_path.relative_to(resolved_root)
            is_contained = True
            break
        except ValueError:
            continue

    if not is_contained:
        allowed_names = [r.name for r in allowed_roots]
        return False, None, (
            f"Path '{clean}' resolves outside allowed folders ({', '.join(allowed_names)}). "
            f"Resolved to: {target_path}"
        )

    return True, target_path, ""

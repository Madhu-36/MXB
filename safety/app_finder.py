"""Application resolution utility for Windows.

Locates executable paths via PATH, Windows Registry App Paths keys,
and standard system installation directories.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import winreg
from pathlib import Path

_SHELL_METACHARS = set("&|;><`$\r\n")

# Common app name synonyms and executables
COMMON_APP_MAP: dict[str, str] = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "firefox": "firefox.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "wordpad": "wordpad.exe",
    "snipping tool": "snippingtool.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "control panel": "control.exe",
}


def _lookup_registry_app_paths(exe_name: str) -> str | None:
    """Look up executable path in Windows Registry App Paths keys."""
    keys_to_check = [
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths"),
    ]

    names_to_try = [exe_name]
    if not exe_name.lower().endswith(".exe"):
        names_to_try.append(f"{exe_name}.exe")

    for hkey, subkey_path in keys_to_check:
        for name in names_to_try:
            try:
                full_path = f"{subkey_path}\\{name}"
                with winreg.OpenKey(hkey, full_path) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    if val and os.path.exists(val.strip('"')):
                        return val.strip('"')
            except OSError:
                pass
    return None


def _check_standard_directories(exe_name: str) -> str | None:
    """Search known application installation directories."""
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    system_root = os.environ.get("SystemRoot", r"C:\Windows")

    candidates = [
        Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(program_files) / "Mozilla Firefox" / "firefox.exe",
        Path(system_root) / "notepad.exe",
        Path(system_root) / "System32" / "notepad.exe",
        Path(system_root) / "System32" / "calc.exe",
        Path(system_root) / "System32" / "mspaint.exe",
        Path(system_root) / "System32" / "cmd.exe",
        Path(system_root) / "System32" / "Taskmgr.exe",
    ]

    target = exe_name.lower()
    if not target.endswith(".exe"):
        target += ".exe"

    for cand in candidates:
        if cand.name.lower() == target and cand.exists():
            return str(cand)

    return None


def find_app_path(app_name: str) -> str | None:
    """Resolve an application name or alias to an executable path.

    Args:
        app_name: Common or friendly application name (e.g. 'chrome', 'notepad').

    Returns:
        Resolved executable path/command or None if not found.
    """
    clean = app_name.strip().lower()
    mapped_exe = COMMON_APP_MAP.get(clean, clean)

    # 1. Check PATH via shutil.which
    which_path = shutil.which(mapped_exe) or shutil.which(f"{mapped_exe}.exe")
    if which_path:
        return which_path

    # 2. Check Windows Registry App Paths
    reg_path = _lookup_registry_app_paths(mapped_exe)
    if reg_path:
        return reg_path

    # 3. Check standard system directories
    std_path = _check_standard_directories(mapped_exe)
    if std_path:
        return std_path

    # If it's a known command that Windows shell can launch (e.g. 'calc', 'notepad')
    if clean in COMMON_APP_MAP:
        return COMMON_APP_MAP[clean]

    return None


def launch_executable(exe_path: str) -> subprocess.Popen[bytes]:
    """Launch an application executable safely without invoking a shell interpreter."""
    target = str(exe_path or "").strip().strip('"')
    if not target:
        raise ValueError("Executable path cannot be empty.")

    if len(target) > 512 or any(ord(ch) < 32 or ord(ch) == 127 for ch in target):
        raise ValueError(f"Rejected unsafe executable specification: '{target}'")

    if any(ch in _SHELL_METACHARS for ch in target) and not Path(target).exists():
        raise ValueError(f"Rejected unsafe executable specification: '{target}'")

    resolved = shutil.which(target) or target
    return subprocess.Popen([resolved], shell=False)

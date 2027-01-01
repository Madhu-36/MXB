"""Windows desktop window management and safe UI typing using user32.dll and keyboard.

Enforces foreground window title checks to ensure typing only occurs
into the intended target application, aborting if focus changes.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable

import config
from safety.logger import log_action

# Windows API definitions via user32.dll
_USER32 = ctypes.windll.user32
_KERNEL32 = ctypes.windll.kernel32

WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def get_foreground_window_title() -> str:
    """Return the title of the currently focused/active desktop window."""
    hwnd = _USER32.GetForegroundWindow()
    if not hwnd:
        return ""
    buffer = ctypes.create_unicode_buffer(512)
    _USER32.GetWindowTextW(hwnd, buffer, 512)
    return buffer.value


def get_foreground_window_process_name() -> str:
    """Return the executable filename (e.g. 'notepad.exe') owning the active window."""
    from ctypes import wintypes

    hwnd = _USER32.GetForegroundWindow()
    if not hwnd:
        return ""

    pid = wintypes.DWORD(0)
    _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    hproc = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""

    try:
        buf_size = wintypes.DWORD(512)
        exe_buf = ctypes.create_unicode_buffer(512)
        if _KERNEL32.QueryFullProcessImageNameW(hproc, 0, exe_buf, ctypes.byref(buf_size)):
            return Path(exe_buf.value).name
    except Exception:
        pass
    finally:
        _KERNEL32.CloseHandle(hproc)

    return ""


def get_foreground_window_info() -> dict[str, str]:
    """Return both title and process name of the active foreground window."""
    return {
        "title": get_foreground_window_title(),
        "process_name": get_foreground_window_process_name(),
    }


def _window_match_rank(title: str, query: str) -> int:
    """Rank title relevance: 0=exact, 1=app title segment, 2=word, 3=substring."""
    lower = title.strip().lower()
    if lower == query:
        return 0
    if (
        lower.endswith(f" - {query}")
        or lower.endswith(f" — {query}")
        or lower.startswith(f"{query} - ")
        or lower.startswith(f"{query} — ")
    ):
        return 1
    if re.search(rf"\b{re.escape(query)}\b", lower):
        return 2
    return 3


def find_windows_matching(substring: str) -> list[int]:
    """Find top-level visible window handles matching substring, ranked by relevance."""
    clean_sub = substring.strip().lower()
    if not clean_sub:
        return []

    ranked_matches: list[tuple[int, int, int]] = []

    def _enum_callback(hwnd, extra):
        if _USER32.IsWindowVisible(hwnd):
            buffer = ctypes.create_unicode_buffer(512)
            _USER32.GetWindowTextW(hwnd, buffer, 512)
            title = buffer.value
            if title.strip() and clean_sub in title.lower():
                rank = _window_match_rank(title, clean_sub)
                ranked_matches.append((rank, len(ranked_matches), hwnd))
        return True

    cb = WNDENUMPROC(_enum_callback)
    _USER32.EnumWindows(cb, 0)
    ranked_matches.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in ranked_matches]


def bring_window_to_front(hwnd: int) -> bool:
    """Restore (only if minimized) and bring specified window handle to foreground."""
    SW_RESTORE = 9
    SW_SHOW = 5
    if hasattr(_USER32, "IsIconic") and _USER32.IsIconic(hwnd):
        _USER32.ShowWindow(hwnd, SW_RESTORE)
    else:
        _USER32.ShowWindow(hwnd, SW_SHOW)
    success = bool(_USER32.SetForegroundWindow(hwnd))
    time.sleep(0.15)
    return success or (_USER32.GetForegroundWindow() == hwnd)


def ensure_app_foreground(
    app_name: str,
    executable: str = "notepad.exe",
    timeout: float = 3.5,
) -> bool:
    """Ensure the target application is running and active in the foreground.

    If not running or not in foreground, launches or focuses it, waiting
    up to `timeout` seconds.
    """
    clean_name = (app_name or "").strip().lower()
    if not clean_name:
        return False

    # 1. Is it already the active foreground window?
    curr_title = get_foreground_window_title().lower()
    if clean_name in curr_title:
        return True

    # 2. Is there an open window matching the app?
    matches = find_windows_matching(clean_name)
    for hwnd in matches[:3]:
        bring_window_to_front(hwnd)
        time.sleep(0.3)
        if clean_name in get_foreground_window_title().lower():
            return True

    # 3. Launch application safely without shell
    try:
        from safety.app_finder import launch_executable
        launch_executable(executable)
    except Exception as exc:
        log_action("launch_app_error", {"app": executable, "error": str(exc)})
        return False

    # 4. Wait for window to appear and take focus
    start = time.time()
    while time.time() - start < timeout:
        matches = find_windows_matching(clean_name)
        if matches:
            bring_window_to_front(matches[0])
            if clean_name in get_foreground_window_title().lower():
                return True
        time.sleep(0.2)

    return clean_name in get_foreground_window_title().lower()


def type_safely_into_foreground(
    text: str,
    expected_app_name: str,
    abort_check: Callable[[], bool] | None = None,
    chunk_size: int = 8,
) -> tuple[bool, str]:
    """Safely type text into the foreground window using keyboard.

    Verifies foreground window title matches expected_app_name beforehand,
    checks focus and kill switch between chunks, prints exactly what is typed,
    and aborts immediately if focus changes mid-way.

    Args:
        text: Text string to type.
        expected_app_name: Substring that must be present in the active window title.
        abort_check: Optional callable returning True when kill switch is active.
        chunk_size: Maximum characters typed between focus checks.

    Returns:
        tuple[bool, str]: (success, status_message)
    """
    import keyboard

    if not isinstance(expected_app_name, str) or not expected_app_name.strip():
        return False, "Aborted typing: expected target application name is empty."
    if not isinstance(text, str):
        return False, "Aborted typing: text payload must be a string."

    expected_lower = expected_app_name.strip().lower()

    # Verify initial focus
    initial_title = get_foreground_window_title()
    if expected_lower not in initial_title.lower():
        msg = f"Aborted typing: expected window '{expected_app_name}', but active window is '{initial_title}'."
        log_action("typing_aborted_wrong_window", {"expected": expected_app_name, "actual": initial_title})
        return False, msg

    print(f'Typing into {expected_app_name}: "{text}"', flush=True)
    log_action("ui_typing_start", {"app": expected_app_name, "chars": len(text)})

    try:
        chunks = [text[i : i + max(1, chunk_size)] for i in range(0, len(text), max(1, chunk_size))]
        for idx, chunk in enumerate(chunks):
            if abort_check and abort_check():
                msg = "Aborted typing: kill switch activated."
                log_action("typing_aborted_kill_switch", {"app": expected_app_name, "chunk": idx})
                return False, msg

            curr_title = get_foreground_window_title()
            if expected_lower not in curr_title.lower():
                msg = f"Aborted typing mid-way: focus changed from '{expected_app_name}' to '{curr_title}'."
                log_action("typing_focus_lost", {"expected": expected_app_name, "current": curr_title, "chunk": idx})
                return False, msg

            keyboard.write(chunk, delay=0.015)

        # Final post-typing focus verification
        after_title = get_foreground_window_title()
        if expected_lower not in after_title.lower():
            msg = f"Warning: Window focus changed from '{expected_app_name}' to '{after_title}' during typing."
            log_action("typing_focus_lost", {"expected": expected_app_name, "final": after_title})
            return False, msg

        log_action("ui_typing_complete", {"app": expected_app_name})
        return True, f'Typed "{text}" into {expected_app_name}.'
    except Exception as exc:
        log_action("typing_exception", {"error": str(exc)})
        return False, f"Failed to type: {exc}"


def save_notepad_file(
    filepath: Path,
    confirm_callback: Callable[[str], bool] | None = None,
) -> tuple[bool, str]:
    """Perform Notepad Ctrl+S save dialog interaction and verify file on disk.

    Args:
        filepath: Full path destination for the file.
        confirm_callback: Confirmation handler if file already exists.

    Returns:
        tuple[bool, str]: (success, status_message)
    """
    import keyboard

    # 1. Overwrite confirmation (fail closed when file exists and no confirm handler exists)
    if filepath.exists():
        if confirm_callback:
            confirmed = confirm_callback(f"File '{filepath.name}' already exists. Overwrite it?")
            if not confirmed:
                log_action("save_notepad_overwrite_denied", {"path": str(filepath)})
                return False, f"Cancelled. Did not overwrite {filepath.name}."
        else:
            log_action("save_notepad_overwrite_denied_no_callback", {"path": str(filepath)})
            return False, f"File '{filepath.name}' already exists and requires confirmation to overwrite."

    # 2. Ensure Notepad is foreground
    if not ensure_app_foreground("notepad"):
        return False, "Notepad is not the active window."

    # 3. Send Ctrl+S
    time.sleep(0.2)
    keyboard.send("ctrl+s")
    time.sleep(0.6)  # Wait for save dialog to open

    # 4. Type the full target path
    print(f'Entering save path: "{filepath}"')
    keyboard.write(str(filepath), delay=0.01)
    time.sleep(0.3)

    # 5. Press Enter to confirm save
    keyboard.send("enter")
    time.sleep(0.8)

    # 6. Verify file exists on disk
    if filepath.exists():
        log_action("save_notepad_success", {"path": str(filepath)})
        return True, f"Done, saved {filepath.name} in {filepath.parent.name}."

    # Fallback check for Windows append of .txt
    alt_txt = filepath.with_suffix(".txt")
    if alt_txt.exists():
        log_action("save_notepad_success", {"path": str(alt_txt)})
        return True, f"Done, saved {alt_txt.name} in {alt_txt.parent.name}."

    return False, f"Could not verify {filepath.name} on disk after saving."

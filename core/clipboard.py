"""Windows system clipboard reader and writer using ctypes and user32.dll."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from time import sleep as _sleep

_USER32 = ctypes.windll.user32
_KERNEL32 = ctypes.windll.kernel32

# Configure 64-bit safe pointer argtypes/restypes for Windows API calls.
_KERNEL32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_KERNEL32.GlobalAlloc.restype = ctypes.c_void_p
_KERNEL32.GlobalLock.argtypes = [ctypes.c_void_p]
_KERNEL32.GlobalLock.restype = ctypes.c_void_p
_KERNEL32.GlobalUnlock.argtypes = [ctypes.c_void_p]
_KERNEL32.GlobalUnlock.restype = wintypes.BOOL
_KERNEL32.GlobalFree.argtypes = [ctypes.c_void_p]
_KERNEL32.GlobalFree.restype = ctypes.c_void_p

_USER32.OpenClipboard.argtypes = [wintypes.HWND]
_USER32.OpenClipboard.restype = wintypes.BOOL
_USER32.CloseClipboard.argtypes = []
_USER32.CloseClipboard.restype = wintypes.BOOL
_USER32.EmptyClipboard.argtypes = []
_USER32.EmptyClipboard.restype = wintypes.BOOL
_USER32.GetClipboardData.argtypes = [wintypes.UINT]
_USER32.GetClipboardData.restype = ctypes.c_void_p
_USER32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
_USER32.SetClipboardData.restype = ctypes.c_void_p

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
MAX_CLIPBOARD_CHARS = 500_000


def _open_clipboard_with_retry(retries: int = 5, delay: float = 0.02) -> bool:
    """Try OpenClipboard with short exponential-friendly pauses for transient Windows locks."""
    attempts = max(1, retries)
    for idx in range(attempts):
        if _USER32.OpenClipboard(None):
            return True
        if idx < attempts - 1:
            _sleep(delay)
    return False


def get_clipboard_text(max_chars: int = MAX_CLIPBOARD_CHARS) -> str:
    """Read UTF-16 text from Windows clipboard."""
    if not _open_clipboard_with_retry():
        return ""
    try:
        handle = _USER32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = _KERNEL32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            text = ctypes.wstring_at(ptr) or ""
            if max_chars > 0 and len(text) > max_chars:
                return text[:max_chars]
            return text
        finally:
            _KERNEL32.GlobalUnlock(handle)
    finally:
        _USER32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Write UTF-16 text to Windows clipboard cleanly, freeing memory on failure."""
    if text is None:
        text = ""
    if not isinstance(text, str) or len(text) > MAX_CLIPBOARD_CHARS:
        return False

    if not _open_clipboard_with_retry():
        return False
    try:
        _USER32.EmptyClipboard()
        encoded = text.encode("utf-16le") + b"\x00\x00"
        handle = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not handle:
            return False

        ptr = _KERNEL32.GlobalLock(handle)
        if not ptr:
            _KERNEL32.GlobalFree(handle)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            _KERNEL32.GlobalUnlock(handle)

        if not _USER32.SetClipboardData(CF_UNICODETEXT, handle):
            _KERNEL32.GlobalFree(handle)
            return False
        return True
    finally:
        _USER32.CloseClipboard()

"""Windows system clipboard reader and writer using ctypes and user32.dll."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_USER32 = ctypes.windll.user32
_KERNEL32 = ctypes.windll.kernel32

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def get_clipboard_text() -> str:
    """Read text from Windows clipboard."""
    if not _USER32.OpenClipboard(None):
        return ""
    try:
        handle = _USER32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = _KERNEL32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            text = ctypes.c_wchar_p(ptr).value or ""
            return text
        finally:
            _KERNEL32.GlobalUnlock(handle)
    finally:
        _USER32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Write text to Windows clipboard."""
    if not _USER32.OpenClipboard(None):
        return False
    try:
        _USER32.EmptyClipboard()
        encoded = text.encode("utf-16le") + b"\x00\x00"
        handle = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not handle:
            return False
        ptr = _KERNEL32.GlobalLock(handle)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            _KERNEL32.GlobalUnlock(handle)
        return bool(_USER32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        _USER32.CloseClipboard()

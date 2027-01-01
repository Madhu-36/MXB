"""Pure Python + Win32 ctypes (user32/gdi32) in-memory screen capture and PNG encoding.

Avoids unsigned native imaging binaries (Safe under Windows Smart App Control)
and never writes screenshots to disk unless explicitly requested by the user.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import struct
import zlib

_USER32 = ctypes.windll.user32
_GDI32 = ctypes.windll.gdi32

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSCREEN = 0
SM_CYSCREEN = 1

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
BI_RGB = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Build a valid PNG chunk with length and CRC32."""
    length = struct.pack(">I", len(data))
    crc = struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    return length + chunk_type + data + crc


def encode_bgra_to_png(bgra_bytes: bytes, width: int, height: int) -> bytes:
    """Encode top-down 32-bit BGRA pixel buffer directly into valid RGB PNG bytes."""
    if not isinstance(bgra_bytes, (bytes, bytearray, memoryview)):
        raise TypeError("bgra_bytes must be a bytes-like object")
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid image dimensions: {width}x{height}")

    expected_len = width * height * 4
    if len(bgra_bytes) < expected_len:
        raise ValueError(f"Insufficient BGRA buffer: expected {expected_len}, got {len(bgra_bytes)}")

    row_stride = width * 4
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)  # Filter type 0 (None)
        row_start = y * row_stride
        row = bgra_bytes[row_start : row_start + row_stride]
        # Swizzle BGRA -> RGBA efficiently via byte slice assignment
        rgba = bytearray(row_stride)
        rgba[0::4] = row[2::4]  # R <- B_offset+2
        rgba[1::4] = row[1::4]  # G
        rgba[2::4] = row[0::4]  # B <- B_offset
        rgba[3::4] = b"\xff" * width
        scanlines.extend(rgba)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)  # 8-bit RGBA
    idat = zlib.compress(bytes(scanlines), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _downsample_bgra_2x(bgra_bytes: bytes, width: int, height: int) -> tuple[bytes, int, int]:
    """Optional pure-Python 2x nearest-neighbor downsampler to keep vision payloads fast."""
    new_w = max(1, width // 2)
    new_h = max(1, height // 2)
    out = bytearray(new_w * new_h * 4)
    src_stride = width * 4
    for ny in range(new_h):
        sy = ny * 2
        row_base = sy * src_stride
        dst_row_base = ny * new_w * 4
        for nx in range(new_w):
            sx_off = row_base + (nx * 2) * 4
            dx_off = dst_row_base + nx * 4
            out[dx_off : dx_off + 4] = bgra_bytes[sx_off : sx_off + 4]
    return bytes(out), new_w, new_h


def downsample_to_max_width(
    bgra_bytes: bytes,
    width: int,
    height: int,
    max_width: int = 1280,
) -> tuple[bytes, int, int]:
    """Iteratively downsample by 2x until width fits within max_width (handles 4K/5K monitors)."""
    cur_bytes, cur_w, cur_h = bgra_bytes, width, height
    while max_width > 0 and cur_w > max_width and cur_w >= 2 and cur_h >= 2:
        cur_bytes, cur_w, cur_h = _downsample_bgra_2x(cur_bytes, cur_w, cur_h)
    return cur_bytes, cur_w, cur_h


def capture_screen_png_bytes(max_width: int = 1280) -> bytes:
    """Capture the primary desktop screen into in-memory PNG bytes via Win32 GDI.

    Raises RuntimeError if no desktop DC is available (e.g. non-interactive session).
    """
    try:
        _USER32.SetProcessDPIAware()
    except Exception:
        pass

    width = int(_USER32.GetSystemMetrics(SM_CXSCREEN))
    height = int(_USER32.GetSystemMetrics(SM_CYSCREEN))
    if width <= 0 or height <= 0:
        raise RuntimeError("No active display geometry detected for screen capture.")

    hscreen_dc = _USER32.GetDC(None)
    if not hscreen_dc:
        raise RuntimeError("Could not acquire screen device context (GetDC failed).")

    hmem_dc = _GDI32.CreateCompatibleDC(hscreen_dc)
    hbmp = _GDI32.CreateCompatibleBitmap(hscreen_dc, width, height)
    old_obj = None
    try:
        if not hmem_dc or not hbmp:
            raise RuntimeError("GDI compatible bitmap allocation failed.")

        old_obj = _GDI32.SelectObject(hmem_dc, hbmp)
        ok = _GDI32.BitBlt(hmem_dc, 0, 0, width, height, hscreen_dc, 0, 0, SRCCOPY | CAPTUREBLT)
        if not ok:
            raise RuntimeError("GDI BitBlt screenshot capture failed.")

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # negative height for top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        buf_size = width * height * 4
        pixel_buf = (ctypes.c_ubyte * buf_size)()
        lines = _GDI32.GetDIBits(hmem_dc, hbmp, 0, height, ctypes.byref(pixel_buf), ctypes.byref(bmi), DIB_RGB_COLORS)
        if lines == 0:
            raise RuntimeError("GDI GetDIBits failed to copy screen pixels.")

        raw_bgra = bytes(pixel_buf)
        raw_bgra, width, height = downsample_to_max_width(raw_bgra, width, height, max_width=max_width)

        return encode_bgra_to_png(raw_bgra, width, height)
    finally:
        if old_obj and hmem_dc:
            _GDI32.SelectObject(hmem_dc, old_obj)
        if hbmp:
            _GDI32.DeleteObject(hbmp)
        if hmem_dc:
            _GDI32.DeleteDC(hmem_dc)
        if hscreen_dc:
            _USER32.ReleaseDC(None, hscreen_dc)


def capture_screen_base64(max_width: int = 1280) -> str:
    """Capture primary desktop screenshot in memory and return base64 PNG string."""
    return base64.b64encode(capture_screen_png_bytes(max_width=max_width)).decode("ascii")

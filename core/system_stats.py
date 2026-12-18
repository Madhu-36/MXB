"""Read-only Windows system health inspector using ctypes kernel32 and stdlib.

Provides battery status, RAM usage, disk space, network reachability,
and system uptime without native third-party packages.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import shutil
import socket
from pathlib import Path
from typing import Any


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def get_battery_status() -> dict[str, Any]:
    """Read battery percentage and AC charging status via kernel32.GetSystemPowerStatus."""
    try:
        sps = _SYSTEM_POWER_STATUS()
        ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps))
        if not ok:
            return {"available": False, "percent": None, "charging": None}

        percent = int(sps.BatteryLifePercent) if sps.BatteryLifePercent <= 100 else None
        ac = None if sps.ACLineStatus == 255 else bool(sps.ACLineStatus == 1)
        no_battery = bool(sps.BatteryFlag & 128)
        return {
            "available": not no_battery and percent is not None,
            "percent": percent,
            "charging": ac,
        }
    except Exception:
        return {"available": False, "percent": None, "charging": None}


def get_memory_status() -> dict[str, Any]:
    """Read physical RAM totals and load percentage via kernel32.GlobalMemoryStatusEx."""
    try:
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        if not ok:
            return {"percent_used": None, "total_gb": None, "available_gb": None}

        gb = 1024 ** 3
        return {
            "percent_used": int(stat.dwMemoryLoad),
            "total_gb": round(stat.ullTotalPhys / gb, 2),
            "available_gb": round(stat.ullAvailPhys / gb, 2),
        }
    except Exception:
        return {"percent_used": None, "total_gb": None, "available_gb": None}


def get_disk_status(drive_path: str | Path | None = None) -> dict[str, Any]:
    """Read disk usage metrics for the given path (default home drive)."""
    target = Path(drive_path) if drive_path else Path.home()
    try:
        usage = shutil.disk_usage(target)
        gb = 1024 ** 3
        pct = round((usage.used / usage.total) * 100, 1) if usage.total else 0.0
        return {
            "path": str(target),
            "total_gb": round(usage.total / gb, 2),
            "free_gb": round(usage.free / gb, 2),
            "percent_used": pct,
        }
    except Exception:
        return {"path": str(target), "total_gb": None, "free_gb": None, "percent_used": None}


def get_uptime_minutes() -> float:
    """Return system uptime in minutes via kernel32.GetTickCount64."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetTickCount64.restype = ctypes.c_uint64
        ms = int(k32.GetTickCount64())
        return round(ms / 60000.0, 1)
    except Exception:
        return 0.0


def get_network_status(host: str = "1.1.1.1", port: int = 53, timeout: float = 0.6) -> dict[str, Any]:
    """Check lightweight TCP network reachability without executing subprocesses."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"online": True}
    except OSError:
        return {"online": False}


def collect_system_snapshot(include_network: bool = False) -> dict[str, Any]:
    """Collect a read-only dictionary summarizing battery, RAM, disk, and uptime."""
    snap: dict[str, Any] = {
        "battery": get_battery_status(),
        "memory": get_memory_status(),
        "disk": get_disk_status(),
        "uptime_minutes": get_uptime_minutes(),
    }
    if include_network:
        snap["network"] = get_network_status()
    return snap

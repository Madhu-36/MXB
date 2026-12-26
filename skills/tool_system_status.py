"""Tool & Skill: Read-only system status (battery, RAM, disk space, uptime, network)."""

from __future__ import annotations

import re
from typing import Any

from core.system_stats import (
    collect_system_snapshot,
    get_battery_status,
    get_disk_status,
    get_memory_status,
    get_network_status,
    get_uptime_minutes,
)
from safety.permissions import PermissionTier
from skills.base import (
    RiskTier,
    SkillContext,
    SkillResult,
    ToolExecutionContext,
    ToolResult,
    register_skill,
    register_tool,
)


_VALID_METRICS = frozenset({"all", "battery", "memory", "disk", "network"})


def _format_uptime_display(minutes: Any) -> str:
    """Format uptime cleanly as hours/minutes while keeping raw minutes clear."""
    if minutes is None:
        return "unavailable"
    try:
        mins = int(minutes)
    except (TypeError, ValueError):
        return str(minutes)
    hours, rem = divmod(max(0, mins), 60)
    if hours > 0:
        return f"{hours}h {rem}m ({mins} minutes)"
    return f"{mins} minutes"


def _format_status(metric: str = "all") -> tuple[str, str, dict[str, Any]]:
    """Build concise spoken reply and detailed breakdown for requested system metric."""
    m = str(metric or "all").strip().lower()

    if m == "battery":
        bat = get_battery_status()
        if not bat.get("available"):
            return "No battery detected on this machine.", "AC power only / battery status unavailable.", bat
        state = "charging" if bat.get("charging") else "on battery"
        return f"Battery is at {bat.get('percent')}% ({state}).", "", bat

    if m == "memory":
        mem = get_memory_status()
        if mem.get("percent_used") is None:
            return "Memory status is currently unavailable.", "", mem
        short = f"Memory usage is {mem['percent_used']} percent ({mem['available_gb']} GB free)."
        return short, f"RAM Total: {mem['total_gb']} GB | Free: {mem['available_gb']} GB", mem

    if m == "disk":
        disk = get_disk_status()
        if disk.get("free_gb") is None:
            return "Disk space status is currently unavailable.", "", disk
        short = f"Disk has {disk['free_gb']} GB free out of {disk['total_gb']} GB."
        return short, "", disk

    if m == "network":
        net = get_network_status()
        return ("Network appears online." if net.get("online") else "Network appears offline."), "", net

    snap = collect_system_snapshot(include_network=False)
    parts: list[str] = []
    detail_lines: list[str] = []

    bat = snap["battery"]
    if bat.get("available"):
        parts.append(f"Battery {bat['percent']}%")
        detail_lines.append(f"Battery: {bat['percent']}% ({'Charging' if bat.get('charging') else 'Discharging'})")

    mem = snap["memory"]
    if mem.get("percent_used") is not None:
        parts.append(f"RAM {mem['percent_used']}% used")
        detail_lines.append(f"Memory: {mem['percent_used']}% ({mem['available_gb']} / {mem['total_gb']} GB free)")

    disk = snap["disk"]
    if disk.get("free_gb") is not None:
        parts.append(f"{disk['free_gb']} GB disk free")
        detail_lines.append(f"Disk ({disk['path']}): {disk['free_gb']} GB free / {disk['total_gb']} GB total")

    detail_lines.append(f"Uptime: {_format_uptime_display(snap.get('uptime_minutes'))}")
    short = ", ".join(parts) + "." if parts else "System metrics unavailable."
    return short, "\n".join(detail_lines), snap


@register_tool(
    name="system_status",
    description="Read-only check of battery level, RAM usage, free disk space, network reachability, and uptime.",
    args_schema={
        "type": "object",
        "properties": {
            "metric": {
                "type": "string",
                "enum": ["all", "battery", "memory", "disk", "network"],
                "default": "all",
                "description": "Specific metric or 'all' summary",
            },
        },
    },
    risk_tier=RiskTier.SAFE,
)
def system_status(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    metric = str(args.get("metric") or "all").strip().lower()
    if metric not in _VALID_METRICS:
        return ToolResult(
            success=False,
            error=f"Unsupported metric: {metric}",
            message=f"Unknown metric '{metric}'. Use all, battery, memory, disk, or network.",
        )

    short, detail, payload = _format_status(metric)
    data: dict[str, Any] = {"stats": payload}
    if detail:
        data["detail"] = detail
    if context.dry_run:
        data["dry_run"] = True
    return ToolResult(success=True, output=payload, message=short, data=data)


@register_skill(
    patterns=[
        r"^(?:what(?:'s| is)\s+(?:my\s+|the\s+)?battery(?:\s+level|\s+status)?|battery\s+status|check\s+battery)[\?\.]?$",
        r"^(?:how\s+much\s+ram|memory\s+usage|check\s+(?:ram|memory))[\?\.]?$",
        r"^(?:how\s+much\s+disk\s+space|disk\s+space|check\s+disk|storage\s+left)[\?\.]?$",
        r"^(?:network\s+status|check\s+(?:network|internet)|am\s+i\s+online)[\?\.]?$",
        r"^(?:system\s+status|pc\s+status|health\s+check)[\?\.]?$",
    ],
    description="Check read-only battery, RAM, disk space, and network ('battery status', 'system status')",
    tier=PermissionTier.READ_ONLY,
    name="check_system_status",
)
def check_system_status(match: re.Match[str], context: SkillContext) -> SkillResult:
    raw = match.group(0).lower()
    if "battery" in raw:
        metric = "battery"
    elif "ram" in raw or "memory" in raw:
        metric = "memory"
    elif "disk" in raw or "storage" in raw:
        metric = "disk"
    elif "network" in raw or "internet" in raw or "online" in raw:
        metric = "network"
    else:
        metric = "all"

    short, detail, _ = _format_status(metric)
    data = {"detail": detail} if detail else {}
    return SkillResult(reply=short, success=True, tier=PermissionTier.READ_ONLY, data=data)

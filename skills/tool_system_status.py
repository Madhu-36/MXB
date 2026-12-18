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


def _format_status(metric: str = "all") -> tuple[str, str, dict[str, Any]]:
    """Build concise spoken reply and detailed breakdown for requested system metric."""
    m = (metric or "all").strip().lower()

    if m == "battery":
        bat = get_battery_status()
        if not bat["available"]:
            return "No battery detected on this machine.", "AC power only / battery status unavailable.", bat
        state = "charging" if bat["charging"] else "on battery"
        return f"Battery is at {bat['percent']} percent, {state}.", "", bat

    if m == "memory":
        mem = get_memory_status()
        short = f"Memory usage is {mem['percent_used']} percent ({mem['available_gb']} GB free)."
        return short, f"RAM Total: {mem['total_gb']} GB | Free: {mem['available_gb']} GB", mem

    if m == "disk":
        disk = get_disk_status()
        short = f"Disk has {disk['free_gb']} GB free out of {disk['total_gb']} GB."
        return short, "", disk

    if m == "network":
        net = get_network_status()
        return ("Network appears online." if net["online"] else "Network appears offline."), "", net

    snap = collect_system_snapshot(include_network=False)
    parts: list[str] = []
    detail_lines: list[str] = []

    bat = snap["battery"]
    if bat["available"]:
        parts.append(f"Battery {bat['percent']}%")
        detail_lines.append(f"Battery: {bat['percent']}% ({'Charging' if bat['charging'] else 'Discharging'})")

    mem = snap["memory"]
    if mem["percent_used"] is not None:
        parts.append(f"RAM {mem['percent_used']}% used")
        detail_lines.append(f"Memory: {mem['percent_used']}% ({mem['available_gb']} / {mem['total_gb']} GB free)")

    disk = snap["disk"]
    if disk["free_gb"] is not None:
        parts.append(f"{disk['free_gb']} GB disk free")
        detail_lines.append(f"Disk ({disk['path']}): {disk['free_gb']} GB free / {disk['total_gb']} GB total")

    detail_lines.append(f"Uptime: {snap['uptime_minutes']} minutes")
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
    metric = args.get("metric", "all")
    short, detail, payload = _format_status(metric)
    data: dict[str, Any] = {"stats": payload}
    if detail:
        data["detail"] = detail
    return ToolResult(success=True, output=payload, message=short, data=data)


@register_skill(
    patterns=[
        r"^(?:what(?:'s| is)\s+(?:my\s+|the\s+)?battery(?:\s+level|\s+status)?|battery\s+status|check\s+battery)[\?\.]?$",
        r"^(?:how\s+much\s+ram|memory\s+usage|check\s+(?:ram|memory))[\?\.]?$",
        r"^(?:how\s+much\s+disk\s+space|disk\s+space|check\s+disk|storage\s+left)[\?\.]?$",
        r"^(?:system\s+status|pc\s+status|health\s+check)[\?\.]?$",
    ],
    description="Check read-only battery, RAM, and disk space ('battery status', 'system status')",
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
    else:
        metric = "all"

    short, detail, _ = _format_status(metric)
    data = {"detail": detail} if detail else {}
    return SkillResult(reply=short, success=True, tier=PermissionTier.READ_ONLY, data=data)

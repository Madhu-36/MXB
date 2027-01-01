"""Tool & Skill: Concise JARVIS-style morning briefing with date, schedule, notes, and opt-in weather."""

from __future__ import annotations

import datetime
import json
import math
import re
import urllib.request
from typing import Any

import config
from core.scheduler import list_pending_events
from core.system_stats import get_battery_status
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


def fetch_weather_summary(
    latitude: float | None = None,
    longitude: float | None = None,
    timeout: float = 3.0,
) -> str | None:
    """Fetch brief current temperature/wind from free no-key Open-Meteo HTTPS endpoint."""
    if not getattr(config, "WEATHER_ENABLED", False):
        return None

    lat_val = config.WEATHER_LATITUDE if latitude is None else latitude
    lon_val = config.WEATHER_LONGITUDE if longitude is None else longitude
    try:
        lat = float(lat_val)
        lon = float(lon_val)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None

    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat:.4f}&longitude={lon:.4f}&current_weather=true"
    )
    try:
        req = urllib.request.Request(url, headers={"user-agent": "MXB-Assistant/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        cur = payload.get("current_weather")
        if not isinstance(cur, dict):
            return None
        temp = cur.get("temperature")
        wind = cur.get("windspeed")
        if isinstance(temp, (int, float)) and not isinstance(temp, bool):
            wind_txt = (
                f" with {wind} km/h wind"
                if isinstance(wind, (int, float)) and not isinstance(wind, bool)
                else ""
            )
            return f"Currently {temp} degrees Celsius{wind_txt}"
    except Exception:
        return None
    return None


def build_morning_briefing(memory_data: dict[str, Any]) -> tuple[str, str]:
    """Assemble concise <20s spoken morning briefing and full HUD detail text."""
    now = datetime.datetime.now()
    addr = memory_data.get("address_term", config.ADDRESS_TERM) or config.ADDRESS_TERM
    date_part = now.strftime("%A, %B %d")

    spoken_bits = [f"Good morning, {addr}. Today is {date_part}."]
    detail_lines = [f"Date: {now.strftime('%A, %B %d, %Y')}"]

    weather = fetch_weather_summary()
    if weather:
        spoken_bits.append(f"{weather}.")
        detail_lines.append(f"Weather: {weather}")

    pending = list_pending_events()
    if pending:
        spoken_bits.append(f"You have {len(pending)} active timer or reminder queued.")
        detail_lines.append(f"Active Schedules ({len(pending)}):")
        for item in pending[:5]:
            detail_lines.append(f"  • [{item.get('kind', 'reminder')}] {item.get('label') or item.get('alert_text')}")
    else:
        detail_lines.append("Active Schedules: None")

    facts: dict[str, Any] = memory_data.get("facts", {})
    if facts:
        first_key, first_val = next(iter(facts.items()))
        spoken_bits.append(f"Remembered note: {first_key} is {first_val}.")
        detail_lines.append(f"Remembered Notes ({len(facts)}):")
        for k, v in list(facts.items())[:6]:
            detail_lines.append(f"  • {k}: {v}")

    bat = get_battery_status()
    if bat["available"]:
        detail_lines.append(f"Battery: {bat['percent']}% ({'Charging' if bat['charging'] else 'On battery'})")
        if bat["percent"] is not None and bat["percent"] < 25 and not bat["charging"]:
            spoken_bits.append(f"Battery is low at {bat['percent']} percent.")

    spoken = " ".join(spoken_bits)
    return spoken, "\n".join(detail_lines)


@register_tool(
    name="morning_briefing",
    description="Deliver a concise morning briefing with date, active reminders/timers, remembered notes, and optional weather.",
    args_schema={"type": "object", "properties": {}},
    risk_tier=RiskTier.SAFE,
)
def morning_briefing(args: dict[str, Any], context: ToolExecutionContext) -> ToolResult:
    spoken, detail = build_morning_briefing(context.memory.data)
    return ToolResult(success=True, output=detail, message=spoken, data={"detail": detail})


@register_skill(
    patterns=[
        r"^(?:good\s+morning|morning\s+briefing|daily\s+briefing)[\.!\?]?$",
    ],
    description="Deliver morning briefing with date, reminders, and remembered notes ('good morning')",
    tier=PermissionTier.READ_ONLY,
    name="good_morning",
)
def good_morning(match: re.Match[str], context: SkillContext) -> SkillResult:
    spoken, detail = build_morning_briefing(context.memory.data)
    return SkillResult(reply=spoken, success=True, tier=PermissionTier.READ_ONLY, data={"detail": detail})

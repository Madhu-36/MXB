"""Tests for pure-ctypes Windows system metrics, proactive scheduling, quiet hours, habits, and briefing."""

from __future__ import annotations

from unittest.mock import patch

from core.system_stats import (
    collect_system_snapshot,
    get_battery_status,
    get_disk_status,
    get_memory_status,
    get_network_status,
    get_uptime_minutes,
)


def test_system_stats_memory_disk_battery_uptime_live():
    mem = get_memory_status()
    assert mem["total_gb"] is not None and mem["total_gb"] > 0
    assert 0 <= mem["percent_used"] <= 100

    disk = get_disk_status()
    assert disk["total_gb"] is not None and disk["total_gb"] > 0
    assert disk["free_gb"] is not None and disk["free_gb"] >= 0

    bat = get_battery_status()
    assert "available" in bat
    if bat["available"]:
        assert 0 <= bat["percent"] <= 100

    assert get_uptime_minutes() >= 0.0

    snap = collect_system_snapshot(include_network=False)
    assert "battery" in snap and "memory" in snap and "disk" in snap and "uptime_minutes" in snap


def test_network_status_handles_offline_cleanly():
    with patch("socket.create_connection", side_effect=OSError("unreachable")):
        res = get_network_status()
        assert res["online"] is False


def test_quiet_hours_wraparound_and_toggle(monkeypatch):
    import datetime
    import config

    monkeypatch.setattr(config, "QUIET_HOURS_ENABLED", True)
    monkeypatch.setattr(config, "QUIET_HOURS_START", 22)
    monkeypatch.setattr(config, "QUIET_HOURS_END", 7)

    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 23, 30)) is True
    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 2, 0)) is True
    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 6, 59)) is True
    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 7, 0)) is False
    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 15, 0)) is False
    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 21, 59)) is False

    # Disabled toggle overrides window
    monkeypatch.setattr(config, "QUIET_HOURS_ENABLED", False)
    assert config.is_quiet_hours(datetime.datetime(2026, 1, 1, 23, 30)) is False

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


def test_scheduler_persists_restores_and_respects_quiet_hours(tmp_path, monkeypatch):
    import json
    import time
    import config
    from core.scheduler import (
        list_pending_events,
        restore_pending_schedules,
        schedule_event,
    )

    rem_file = tmp_path / "reminders.json"
    monkeypatch.setattr(config, "QUIET_HOURS_ENABLED", False)

    # Write one expired item and one future item simulating restart recovery
    now = time.time()
    rem_file.write_text(json.dumps([
        {"id": "old1", "kind": "reminder", "alert_text": "Stale", "fire_at": now - 100},
        {"id": "fut1", "kind": "reminder", "alert_text": "Future check", "fire_at": now + 60},
    ]), encoding="utf-8")

    with patch("threading.Thread") as mock_thread:
        restored = restore_pending_schedules(on_fire=lambda m: None, store_path=rem_file)
        assert restored == 1
        mock_thread.return_value.start.assert_called_once()

    pending = list_pending_events(store_path=rem_file)
    assert len(pending) == 1
    assert pending[0]["id"] == "fut1"

    # Scheduling new timer writes to file and fires callback synchronously when thread runs
    fired = []
    schedule_event("timer", delay_seconds=0.05, alert_text="Timer done", on_fire=fired.append, store_path=rem_file)
    time.sleep(0.2)
    assert fired == ["Timer done"]

    # Quiet hours suppresses reminder spoken callback deterministically
    monkeypatch.setattr(config, "is_quiet_hours", lambda now=None: True)
    quiet_fired = []
    schedule_event("reminder", delay_seconds=0.02, alert_text="Quiet test", on_fire=quiet_fired.append, store_path=rem_file)
    time.sleep(0.15)
    assert quiet_fired == []


def test_habit_detector_suggests_once_and_respects_dont_ask_again(tmp_path):
    import json
    from core.habits import detect_recurring_habit, record_habit_outcome
    from memory.store import Memory

    mem = Memory(filepath=tmp_path / "mem.json")
    log_path = tmp_path / "action_log.jsonl"

    # Log same 3-step sequence around 09:xx across 3 distinct days
    entries = []
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        entries.append({"timestamp": f"{day}T09:05:00", "action": "open_app", "details": {"app": "notepad"}})
        entries.append({"timestamp": f"{day}T09:06:00", "action": "write_file", "details": {"bytes": 12}})
        entries.append({"timestamp": f"{day}T09:08:00", "action": "web_search", "details": {"query": "news"}})

    log_path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

    # 1. Should detect candidate once
    suggestion = detect_recurring_habit(mem, log_file=log_path)
    assert suggestion is not None
    assert suggestion.days_count == 3
    assert "macro" in suggestion.prompt.lower()

    # 2. Recording declined outcome prevents suggesting same pattern again
    record_habit_outcome(mem, suggestion.signature, accepted=False)
    assert detect_recurring_habit(mem, log_file=log_path) is None

    # 3. Recording "don't ask again" permanently mutes future patterns
    record_habit_outcome(mem, "other|sig", accepted=False, mute_forever=True)
    reloaded = Memory(filepath=tmp_path / "mem.json")
    assert reloaded.data["habit_suggestions_muted"] is True
    assert detect_recurring_habit(reloaded, log_file=log_path) is None


def test_morning_briefing_tool_and_legacy_trigger(tmp_path, monkeypatch):
    import json
    from unittest.mock import MagicMock
    import config
    from core.brain import Brain
    from memory.store import Memory
    from skills.base import ToolExecutionContext
    from skills.tool_morning_briefing import morning_briefing

    mem = Memory(filepath=tmp_path / "mem.json")
    mem.set_fact("standup", "10 AM")
    monkeypatch.setattr(config, "REMINDERS_FILE", tmp_path / "empty_rem.json")
    monkeypatch.setattr(config, "WEATHER_ENABLED", True)

    fake_resp = MagicMock()
    fake_resp.__enter__ = MagicMock(return_value=fake_resp)
    fake_resp.__exit__ = MagicMock(return_value=False)
    fake_resp.read.return_value = json.dumps({
        "current_weather": {"temperature": 26.4, "windspeed": 8.2}
    }).encode("utf-8")

    with patch("urllib.request.urlopen", return_value=fake_resp):
        ctx = ToolExecutionContext(memory=mem)
        res = morning_briefing({}, ctx)

    assert res.success is True
    assert "Good morning, M." in res.message
    assert "26.4 degrees Celsius" in res.message
    assert "standup is 10 AM" in res.message
    assert "standup: 10 AM" in res.data["detail"]

    # Also test offline resilience + legacy 'good morning' route
    monkeypatch.setattr(config, "WEATHER_ENABLED", False)
    brain = Brain(memory=mem)
    brain._llm_fallback_announced = True
    legacy_res = brain.process("good morning")
    assert legacy_res.success is True
    assert "Good morning, M." in legacy_res.reply


def test_fetch_weather_summary_reads_live_config_and_validates_coords(monkeypatch):
    import json
    from unittest.mock import MagicMock
    import config
    from skills.tool_morning_briefing import fetch_weather_summary

    monkeypatch.setattr(config, "WEATHER_ENABLED", True)
    monkeypatch.setattr(config, "WEATHER_LATITUDE", 51.5074)
    monkeypatch.setattr(config, "WEATHER_LONGITUDE", -0.1278)

    seen_urls = []
    fake_resp = MagicMock()
    fake_resp.__enter__ = MagicMock(return_value=fake_resp)
    fake_resp.__exit__ = MagicMock(return_value=False)
    fake_resp.read.return_value = json.dumps(["unexpected", "list"]).encode("utf-8")

    def fake_urlopen(req, timeout=None):
        seen_urls.append(req.full_url)
        return fake_resp

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        assert fetch_weather_summary() is None
        assert "latitude=51.5074&longitude=-0.1278" in seen_urls[0]

    # Out-of-range coordinates must return None without network call
    with patch("urllib.request.urlopen") as mock_open:
        assert fetch_weather_summary(latitude=95.0, longitude=10.0) is None
        assert fetch_weather_summary(latitude=12.0, longitude=200.0) is None
        mock_open.assert_not_called()


def test_scheduler_survives_corrupt_entries_and_cancels_cleanly(tmp_path):
    import json
    import time
    import pytest
    from core.scheduler import (
        list_pending_events,
        remove_scheduled_item,
        restore_pending_schedules,
        schedule_event,
    )

    rem_file = tmp_path / "reminders.json"
    future = time.time() + 120
    rem_file.write_text(json.dumps([
        "not_a_dict",
        {"id": "bad_ts", "kind": "timer", "alert_text": "bad", "fire_at": "invalid"},
        {"id": "nan_ts", "kind": "timer", "alert_text": "nan", "fire_at": float("nan")},
        {"id": "good1", "kind": "timer", "alert_text": "ok", "fire_at": future},
    ]), encoding="utf-8")

    pending = list_pending_events(store_path=rem_file)
    assert [p["id"] for p in pending] == ["good1"]

    with patch("threading.Thread"):
        assert restore_pending_schedules(store_path=rem_file) == 1

    # Negative/NaN delays rejected cleanly
    with pytest.raises(ValueError):
        schedule_event("timer", -1.0, "bad", store_path=rem_file)
    with pytest.raises(ValueError):
        schedule_event("timer", float("nan"), "bad", store_path=rem_file)

    # Cancelling a pending timer prevents callback from firing
    fired = []
    ev_id = schedule_event("timer", delay_seconds=0.25, alert_text="Should not fire", on_fire=fired.append, store_path=rem_file)
    assert remove_scheduled_item(ev_id, store_path=rem_file) is True
    time.sleep(0.35)
    assert fired == []


def test_habits_tolerates_malformed_lines_and_proactive_macro_supports_urls(tmp_path, monkeypatch):
    import json
    import config
    from core.habits import detect_recurring_habit
    from main import check_proactive_habit_offer
    from memory.store import Memory

    mem = Memory(filepath=tmp_path / "mem.json")
    log_path = tmp_path / "action_log.jsonl"

    lines = ["{not json", "[]", json.dumps({"timestamp": "bad-date", "action": "open_url", "details": {"url": "https://x.com"}})]
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        lines.append(json.dumps({"timestamp": f"{day}T09:10:00", "action": "open_app", "details": {"app": "notepad"}}))
        lines.append(json.dumps({"timestamp": f"{day}T09:11:00", "action": "open_url", "details": {"url": "https://github.com/Madhu-36/MXB"}}))
        lines.append(json.dumps({"timestamp": f"{day}T09:12:00", "action": "tell_time", "details": {}}))
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Bounded tail & malformed lines handled cleanly
    assert detect_recurring_habit(mem, log_file=log_path, min_days=0) is None
    monkeypatch.setattr(config, "PROACTIVE_HABITS_ENABLED", True)
    monkeypatch.setattr(config, "is_quiet_hours", lambda now=None: False)

    assert check_proactive_habit_offer(mem, confirm_handler=lambda p: True, log_file=log_path) is True
    macro = mem.get_macro("habit_09h")
    assert macro is not None
    assert any(s["tool"] == "open_url" for s in macro)

"""Global pytest fixtures guaranteeing isolated config & temporary disk state across tests."""

from __future__ import annotations

import pytest

import config
from core.planner import invalidate_planner_prompt_cache
from skills.tool_look_at_screen import reset_screen_session_permission


@pytest.fixture(autouse=True)
def _isolate_mxb_globals(tmp_path, monkeypatch):
    """Restore mutable config globals and redirect persistent reminder file per test."""
    orig_user = config.USER_NAME
    orig_addr = config.ADDRESS_TERM
    orig_spoken = config.ADDRESS_TERM_SPOKEN
    orig_silent = config.SILENT_MODE
    orig_habits = config.PROACTIVE_HABITS_ENABLED
    orig_weather = config.WEATHER_ENABLED

    monkeypatch.setattr(config, "REMINDERS_FILE", tmp_path / "test_reminders.json")
    # Isolate unit tests from physical Windows keystrokes and low-level WH_KEYBOARD_LL hooks
    monkeypatch.setattr("keyboard.is_pressed", lambda key: False)
    yield

    config.USER_NAME = orig_user
    config.ADDRESS_TERM = orig_addr
    config.ADDRESS_TERM_SPOKEN = orig_spoken
    config.SILENT_MODE = orig_silent
    config.PROACTIVE_HABITS_ENABLED = orig_habits
    config.WEATHER_ENABLED = orig_weather
    invalidate_planner_prompt_cache()
    reset_screen_session_permission()

"""Tests for flexible Notepad UI typing/saving phrasings and extended date skills."""

from __future__ import annotations

import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import config
from core.brain import Brain
from memory.store import Memory
from skills import load_all_skills


@pytest.fixture
def brain(tmp_path):
    mem = Memory(filepath=tmp_path / "test_memory.json")
    mock_speaker = MagicMock()
    return Brain(memory=mem, speaker=mock_speaker)


# ---------------------------------------------------------------------------
# 15+ Phrasings for Notepad Typing and Saving
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "phrasing",
    [
        "enter what is your name in notepad",
        "type hello world in notepad",
        "write welcome to mxb into notepad",
        "put testing into notepad",
        "open notepad and type hello world",
        "open notepad and enter what is your name",
        "open notepad and write testing 1 2 3",
        "open notepad and put sample text into notepad",
        "put system log into notepad",
        "type buy groceries in notepad",
        "type python rocks into notepad and save it as test in documents",
        "enter user guide in notepad and save as guide in documents",
        "open notepad and write hello world and save it as test in documents",
        "open notepad and type my notes and save file as test in documents",
        "save it as test in documents",
        "save as test in documents",
        "save file as test in documents",
        "write meeting notes in notepad and save file as notes in documents",
    ],
)
def test_notepad_phrasings_routed(brain, phrasing, tmp_path, monkeypatch):
    """Verify that all flexible Notepad phrasings are successfully matched and routed."""
    monkeypatch.setattr(config, "DEFAULT_SAVE_DIR", tmp_path)

    # Mock window control functions so UI actions succeed without physical desktop interaction
    with patch("skills.notepad_ui.ensure_app_foreground", return_value=True), \
         patch("skills.notepad_ui.type_safely_into_foreground", return_value=(True, "Typed successfully")), \
         patch("skills.notepad_ui.save_notepad_file", return_value=(True, "Saved successfully")):

        res = brain.process(phrasing)
        assert res.success is True
        assert not res.reply.startswith("Sorry, I don't know how to do that yet")


# ---------------------------------------------------------------------------
# Extended Date Skills Tests
# ---------------------------------------------------------------------------

def test_what_is_the_date(brain):
    res = brain.process("what's the date")
    assert res.success is True
    assert "Today is" in res.reply


def test_what_day_is_it(brain):
    res = brain.process("what day is it")
    assert res.success is True
    assert "Today is" in res.reply
    # Verify current weekday name is present
    today_name = datetime.date.today().strftime("%A")
    assert today_name in res.reply


def test_what_is_tomorrow_date(brain):
    res = brain.process("what is tomorrow's date")
    assert res.success is True
    assert "Tomorrow is" in res.reply
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    assert tomorrow.strftime("%B") in res.reply


def test_what_is_date_next_friday(brain):
    res = brain.process("what's the date next Friday")
    assert res.success is True
    assert "Next Friday is" in res.reply


def test_what_is_date_next_monday(brain):
    res = brain.process("what is the date next monday")
    assert res.success is True
    assert "Next Monday is" in res.reply


# ---------------------------------------------------------------------------
# App Whitelist Approval Test
# ---------------------------------------------------------------------------

def test_app_approval_flow(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    mock_speaker = MagicMock()

    # Callback simulating user voice/terminal saying "yes" to add Chrome
    def mock_confirm(prompt):
        assert "Chrome isn't on my allowed list. Add it?" in prompt
        return True

    brain = Brain(memory=mem, speaker=mock_speaker, confirm_callback=mock_confirm)

    with patch("subprocess.Popen") as mock_popen, \
         patch("safety.app_finder.find_app_path", return_value="C:\\Program Files\\Google\\Chrome\\chrome.exe"):

        res = brain.process("open Chrome")
        assert res.success is True
        assert "Opened Chrome" in res.reply
        assert mem.is_app_whitelisted("chrome")
        mock_popen.assert_called_once()


def test_type_safely_aborts_mid_way_on_focus_change():
    """Verify chunked typing aborts immediately if active window focus shifts mid-typing."""
    from core.window_control import type_safely_into_foreground

    # Initial check: Notepad, Chunk 1 check: Notepad, Chunk 2 check: Chrome!
    titles = iter(["Untitled - Notepad", "Untitled - Notepad", "Google Chrome"])
    written_chunks = []

    with patch("core.window_control.get_foreground_window_title", side_effect=lambda: next(titles, "Google Chrome")), \
         patch("keyboard.write", side_effect=lambda c, delay=0: written_chunks.append(c)):
        ok, msg = type_safely_into_foreground("abcdefghijklmnop", "notepad", chunk_size=8)

    assert ok is False
    assert "mid-way" in msg.lower()
    # Must stop after the first 8-character chunk and never type the second chunk into Chrome!
    assert written_chunks == ["abcdefgh"]


def test_type_safely_aborts_on_kill_switch():
    """Verify chunked typing stops immediately when abort_check signals True."""
    from core.window_control import type_safely_into_foreground

    written_chunks = []
    with patch("core.window_control.get_foreground_window_title", return_value="Untitled - Notepad"), \
         patch("keyboard.write", side_effect=lambda c, delay=0: written_chunks.append(c)):
        ok, msg = type_safely_into_foreground(
            "secret text here", "notepad", abort_check=lambda: True, chunk_size=4
        )

    assert ok is False
    assert "kill switch" in msg.lower()
    assert written_chunks == []


def test_save_notepad_fails_closed_when_exists_without_confirm(tmp_path):
    """Verify save_notepad_file refuses to overwrite existing file if no confirm handler is given."""
    from core.window_control import save_notepad_file

    target = tmp_path / "existing.txt"
    target.write_text("important data", encoding="utf-8")

    ok, msg = save_notepad_file(target, confirm_callback=None)
    assert ok is False
    assert "confirmation" in msg.lower()
    assert target.read_text(encoding="utf-8") == "important data"


def test_get_datetime_abbreviations_and_invalid_weekdays(tmp_path):
    """Verify get_datetime supports weekday abbreviations and rejects unrecognized weekdays."""
    from skills.base import ToolExecutionContext
    from skills.tool_get_datetime import get_datetime

    ctx = ToolExecutionContext(memory=Memory(filepath=tmp_path / "mem.json"))

    res_abbr = get_datetime({"query_type": "relative", "relative_day": "fri"}, ctx)
    assert res_abbr.success is True
    assert "Next Friday is" in res_abbr.message

    res_prefixed = get_datetime({"query_type": "relative", "relative_day": "next mon"}, ctx)
    assert res_prefixed.success is True
    assert "Next Monday is" in res_prefixed.message

    res_bad = get_datetime({"query_type": "relative", "relative_day": "funday"}, ctx)
    assert res_bad.success is False
    assert "unrecognized" in res_bad.error.lower()


def test_timer_and_reminder_guard_zero_negative_and_excessive_durations(tmp_path):
    """Verify set_timer and set_reminder reject zero, negative, and >24h bounds."""
    from skills.base import ToolExecutionContext
    from skills.tool_set_timer import set_timer
    from skills.tool_set_reminder import set_reminder

    ctx = ToolExecutionContext(memory=Memory(filepath=tmp_path / "mem.json"))

    assert set_timer({"duration": 0, "unit": "minute"}, ctx).success is False
    assert set_timer({"duration": -5, "unit": "second"}, ctx).success is False
    assert set_timer({"duration": 25, "unit": "hour"}, ctx).success is False

    assert set_reminder({"message": "Ping", "minutes": 0}, ctx).success is False
    assert set_reminder({"message": "Ping", "minutes": -1}, ctx).success is False
    assert set_reminder({"message": "Ping", "minutes": 1500}, ctx).success is False
    assert set_reminder({"message": "", "minutes": 5}, ctx).success is False


def test_type_safely_rejects_empty_expected_app_and_non_string_text():
    from core.window_control import ensure_app_foreground, type_safely_into_foreground

    with patch("core.window_control.get_foreground_window_title", return_value="Any Window"), \
         patch("keyboard.write") as mock_write:
        ok_empty, msg_empty = type_safely_into_foreground("hi", "   ")
        assert ok_empty is False
        assert "empty" in msg_empty.lower()

        ok_type, msg_type = type_safely_into_foreground(123, "notepad")
        assert ok_type is False
        assert "string" in msg_type.lower()
        mock_write.assert_not_called()

    assert ensure_app_foreground("   ") is False

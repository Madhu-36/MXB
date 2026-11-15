"""Tests for MXB v0.1 – command router and skills."""

from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Add project root to path so we can import mxb
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mxb


# ---------------------------------------------------------------------------
# Router tests
# ---------------------------------------------------------------------------

class TestRouter:
    """Tests for the route_command function."""

    def test_empty_input_returns_fallback(self):
        assert mxb.route_command("") == "I didn't catch that."

    def test_whitespace_only_returns_fallback(self):
        assert mxb.route_command("   ") == "I didn't catch that."

    def test_unknown_command_returns_sorry(self):
        result = mxb.route_command("fly me to the moon")
        assert "don't know how to do that" in result

    def test_first_match_wins(self):
        """Router should match skills in registration order."""
        result = mxb.route_command("open notepad")
        assert "Opened" in result or "not in the whitelist" in result


# ---------------------------------------------------------------------------
# Skill: open_app
# ---------------------------------------------------------------------------

class TestOpenApp:
    """Tests for the open_app skill."""

    @patch("mxb.subprocess.Popen")
    def test_open_whitelisted_app(self, mock_popen):
        result = mxb.route_command("open notepad")
        assert "Opened notepad" in result
        mock_popen.assert_called_once()

    @patch("mxb.subprocess.Popen")
    def test_open_calculator_alias(self, mock_popen):
        result = mxb.route_command("open calculator")
        assert "Opened calculator" in result

    def test_open_blocked_app(self):
        result = mxb.route_command("open virus.exe")
        assert "not in the whitelist" in result

    @patch("mxb.subprocess.Popen")
    def test_launch_synonym(self, mock_popen):
        result = mxb.route_command("launch notepad")
        assert "Opened" in result

    @patch("mxb.subprocess.Popen")
    def test_start_synonym(self, mock_popen):
        result = mxb.route_command("start explorer")
        assert "Opened" in result

    @patch("mxb.subprocess.Popen", side_effect=FileNotFoundError("not found"))
    def test_open_app_failure(self, mock_popen):
        result = mxb.route_command("open notepad")
        assert "Failed" in result


# ---------------------------------------------------------------------------
# Skill: write_note
# ---------------------------------------------------------------------------

class TestWriteNote:
    """Tests for the write_note skill."""

    def test_write_note_creates_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mxb, "DEFAULT_SAVE_DIR", tmp_path)
        result = mxb.route_command("write note called myfile with hello world")
        assert "saved myfile.txt" in result
        assert (tmp_path / "myfile.txt").read_text() == "hello world"

    def test_write_note_with_txt_extension(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mxb, "DEFAULT_SAVE_DIR", tmp_path)
        result = mxb.route_command("write note called test.txt with some content")
        assert "saved test.txt" in result
        assert (tmp_path / "test.txt").exists()

    def test_create_file_synonym(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mxb, "DEFAULT_SAVE_DIR", tmp_path)
        result = mxb.route_command("create file called notes with remember this")
        assert "saved notes.txt" in result

    def test_save_note_synonym(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mxb, "DEFAULT_SAVE_DIR", tmp_path)
        result = mxb.route_command("save note called memo with buy milk")
        assert "saved memo.txt" in result
        assert (tmp_path / "memo.txt").read_text() == "buy milk"


# ---------------------------------------------------------------------------
# Skill: web_search
# ---------------------------------------------------------------------------

class TestWebSearch:
    """Tests for the web_search skill."""

    @patch("mxb.webbrowser.open")
    def test_search_opens_browser(self, mock_open):
        result = mxb.route_command("search for python tutorials")
        assert "Searching the web" in result
        mock_open.assert_called_once()
        url = mock_open.call_args[0][0]
        assert "google.com/search" in url
        assert "python+tutorials" in url

    @patch("mxb.webbrowser.open")
    def test_google_synonym(self, mock_open):
        result = mxb.route_command("google weather today")
        assert "Searching" in result

    @patch("mxb.webbrowser.open")
    def test_look_up_synonym(self, mock_open):
        result = mxb.route_command("look up best restaurants")
        assert "Searching" in result


# ---------------------------------------------------------------------------
# Skill: set_timer
# ---------------------------------------------------------------------------

class TestSetTimer:
    """Tests for the set_timer skill."""

    def test_timer_seconds(self):
        result = mxb.route_command("set timer for 5 seconds")
        assert "Timer set for 5 second" in result

    def test_timer_minutes(self):
        result = mxb.route_command("set a timer for 10 minutes")
        assert "Timer set for 10 minute" in result

    def test_timer_hours(self):
        result = mxb.route_command("set timer for 1 hour")
        assert "Timer set for 1 hour" in result

    def test_remind_me_synonym(self):
        result = mxb.route_command("remind me for 30 min")
        assert "Timer set" in result


# ---------------------------------------------------------------------------
# Skill: tell_time
# ---------------------------------------------------------------------------

class TestTellTime:
    """Tests for the tell_time skill."""

    def test_what_time_is_it(self):
        result = mxb.route_command("what time is it")
        assert "It's" in result
        # Should contain AM or PM
        assert "AM" in result or "PM" in result

    def test_current_time(self):
        result = mxb.route_command("current time")
        assert "It's" in result


# ---------------------------------------------------------------------------
# Skill: tell_date
# ---------------------------------------------------------------------------

class TestTellDate:
    """Tests for the tell_date skill."""

    def test_whats_today_date(self):
        result = mxb.route_command("what's today's date")
        assert "Today is" in result

    def test_date_today(self):
        result = mxb.route_command("date today")
        assert "Today is" in result


# ---------------------------------------------------------------------------
# Skill: help
# ---------------------------------------------------------------------------

class TestHelp:
    """Tests for the help skill."""

    def test_help_lists_skills(self):
        result = mxb.route_command("help")
        assert "what I can do" in result
        assert "Open a whitelisted application" in result

    def test_what_can_you_do(self):
        result = mxb.route_command("what can you do")
        assert "what I can do" in result

    def test_commands(self):
        result = mxb.route_command("commands")
        assert "what I can do" in result


# ---------------------------------------------------------------------------
# Memory tests
# ---------------------------------------------------------------------------

class TestMemory:
    """Tests for memory load/save."""

    def test_load_memory_defaults(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mxb, "MEMORY_FILE", tmp_path / "mem.json")
        mem = mxb.load_memory()
        assert "corrections" in mem
        assert "favourite_folders" in mem
        assert "app_aliases" in mem

    def test_save_and_load_memory(self, tmp_path, monkeypatch):
        mem_path = tmp_path / "mem.json"
        monkeypatch.setattr(mxb, "MEMORY_FILE", mem_path)
        data = {"corrections": {"foo": "bar"}, "favourite_folders": {}, "app_aliases": {}}
        mxb.save_memory(data)
        loaded = mxb.load_memory()
        assert loaded["corrections"]["foo"] == "bar"


# ---------------------------------------------------------------------------
# Action log tests
# ---------------------------------------------------------------------------

class TestActionLog:
    """Tests for the action logger."""

    def test_log_action_writes_jsonl(self, tmp_path, monkeypatch):
        log_path = tmp_path / "log.jsonl"
        monkeypatch.setattr(mxb, "LOG_FILE", log_path)
        mxb.log_action("test_action", {"key": "value"})
        lines = log_path.read_text().strip().split("\n")
        assert len(lines) == 1
        entry = json.loads(lines[0])
        assert entry["action"] == "test_action"
        assert entry["details"]["key"] == "value"
        assert "timestamp" in entry

    def test_log_action_appends(self, tmp_path, monkeypatch):
        log_path = tmp_path / "log.jsonl"
        monkeypatch.setattr(mxb, "LOG_FILE", log_path)
        mxb.log_action("first")
        mxb.log_action("second")
        lines = log_path.read_text().strip().split("\n")
        assert len(lines) == 2

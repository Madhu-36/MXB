"""Unit tests for individual skills and auto-registration."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import config
from memory.store import Memory
from safety.permissions import PermissionTier
from skills import load_all_skills
from skills.base import SkillContext, SkillResult
from skills.apps import open_app
from skills.datetime_skill import tell_date, tell_time
from skills.help_skill import show_help
from skills.notes import write_note
from skills.timer import set_timer
from skills.web import web_search


@pytest.fixture
def context(tmp_path):
    mem = Memory(filepath=tmp_path / "test_memory.json")
    mock_speaker = MagicMock()
    return SkillContext(memory=mem, speaker=mock_speaker)


def test_auto_registration():
    all_skills = load_all_skills()
    skill_names = {s.name for s in all_skills}
    assert "open_app" in skill_names
    assert "write_note" in skill_names
    assert "web_search" in skill_names
    assert "set_timer" in skill_names
    assert "tell_time" in skill_names
    assert "tell_date" in skill_names
    assert "show_help" in skill_names


def test_open_app_whitelisted(context):
    match = re.match(r"^open\s+(.+)$", "open notepad")
    with patch("subprocess.Popen") as mock_popen:
        res = open_app(match, context)
        assert res.success is True
        assert "Opened notepad" in res.reply
        mock_popen.assert_called_once()


def test_open_app_blocked(context):
    match = re.match(r"^open\s+(.+)$", "open dangerous_script.bat")
    res = open_app(match, context)
    assert res.success is False
    assert "not in the whitelist" in res.reply


def test_write_note(context, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_SAVE_DIR", tmp_path)
    match = re.match(
        r"(?:write|create|save)\s+(?:a\s+)?(?:note|file)\s+(?:called|named|as)\s+"
        r"(.+?)\s+(?:in\s+(.+?)\s+)?(?:with|containing|that says|saying)\s+(.+)",
        "write note called ideas in documents with voice assistants are cool",
    )
    res = write_note(match, context)
    assert res.success is True
    assert "saved ideas.txt" in res.reply
    created_file = tmp_path / "ideas.txt"
    assert created_file.exists()
    assert created_file.read_text(encoding="utf-8") == "voice assistants are cool"


def test_web_search(context):
    match = re.match(r"^(?:search|google|look up|find)\s+(?:for\s+)?(.+)$", "search for python 3.14")
    with patch("webbrowser.open") as mock_open:
        res = web_search(match, context)
        assert res.success is True
        assert "Searching the web for python 3.14" in res.reply
        mock_open.assert_called_once()


def test_set_timer(context):
    match = re.match(
        r"(?:set\s+(?:a\s+)?timer|remind me)\s+(?:for\s+)?(\d+)\s*(second|minute|min|hour|hr)s?",
        "set a timer for 10 seconds",
    )
    res = set_timer(match, context)
    assert res.success is True
    assert "Timer set for 10 seconds" in res.reply
    assert res.data["seconds"] == 10


def test_tell_time(context):
    match = re.match(r"(?:what\s+time\s+is\s+it)", "what time is it")
    res = tell_time(match, context)
    assert res.success is True
    assert "It's" in res.reply


def test_tell_date(context):
    match = re.match(r"(?:what's\s+today's\s+date)", "what's today's date")
    res = tell_date(match, context)
    assert res.success is True
    assert "Today is" in res.reply


def test_show_help(context):
    match = re.match(r"^help$", "help")
    res = show_help(match, context)
    assert res.success is True
    assert "Here's what I can do:" in res.reply


def test_folder_alias_resolution_and_web_sanitization(context, tmp_path, monkeypatch):
    from safety.path_validator import resolve_folder_alias

    monkeypatch.setattr(config, "DEFAULT_SAVE_DIR", tmp_path)
    context.memory.set_favourite_folder("work", str(tmp_path / "Work"))

    assert resolve_folder_alias("documents") == tmp_path
    assert resolve_folder_alias("Desktop") == Path.home() / "Desktop"
    assert resolve_folder_alias("downloads") == Path.home() / "Downloads"
    assert resolve_folder_alias("pictures") == Path.home() / "Pictures"
    assert resolve_folder_alias("work", context.memory.data.get("favourite_folders")) == tmp_path / "Work"

    # Web search sanitizes control characters and rejects empty/oversized queries
    with patch("webbrowser.open") as mock_open:
        m_ctrl = re.match(r"^(?:search|google|look up|find)\s+(?:for\s+)?(.+)$", "search for clean\x00\tquery", re.I)
        assert m_ctrl is not None
        res_ok = web_search(m_ctrl, context)
        assert res_ok.success is True
        assert res_ok.data["query"] == "clean query"
        mock_open.assert_called_once()

        m_long = re.match(r"^(?:search|google|look up|find)\s+(?:for\s+)?(.+)$", "search for " + ("q" * 600), re.I)
        res_long = web_search(m_long, context)
        assert res_long.success is False
        assert mock_open.call_count == 1

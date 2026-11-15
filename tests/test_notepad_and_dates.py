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

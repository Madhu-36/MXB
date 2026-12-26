"""Deep test suite for vocative speech rules, follow-up conversation window,
pronoun/referent extraction, and STT error handling.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import config
from core.conversation import (
    ConversationSession,
    extract_referents_from_actions,
    is_conversation_exit_phrase,
)
from hud.controller import HeadlessHUD
from hud.state import HUDState
import stt


# ---------------------------------------------------------------------------
# 1. Vocative Speech Formatting Matrix Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("input_text,expected_spoken", [
    # Vocative at sentence end
    ("Done, M.", "Done, Em."),
    ("Good morning, M.", "Good morning, Em."),
    ("Thanks, M!", "Thanks, Em!"),
    ("Understood, M.", "Understood, Em."),
    ("Here is the summary, M.", "Here is the summary, Em."),
    ("Are you ready, M?", "Are you ready, Em?"),
    ("Nice to see you, M.", "Nice to see you, Em."),
    
    # Vocative at sentence start
    ("M, check my unread emails.", "Em, check my unread emails."),
    ("M, open Chrome.", "Em, open Chrome."),
    ("M. What time is it?", "Em. What time is it?"),
    ("M, what's on the schedule?", "Em, what's on the schedule?"),

    # Vocative following greetings and calling phrases
    ("Good morning M", "Good morning Em"),
    ("Good evening M", "Good evening Em"),
    ("Hello M", "Hello Em"),
    ("Hi M", "Hi Em"),
    ("Hey M, how are you?", "Hey Em, how are you?"),
    ("Thank you M", "Thank you Em"),
    ("I'll call you M from now on.", "I'll call you Em from now on."),
    ("address me as M", "address me as Em"),
])
def test_format_for_speech_transforms_vocative_m_to_em(input_text, expected_spoken):
    result = config.format_for_speech(input_text)
    assert result == expected_spoken


@pytest.mark.parametrize("non_vocative_text", [
    # Measurements and numeric quantities
    "5 M",
    "10 M / s",
    "100 M",
    "4.2 M downloads",
    "50 M",
    "0.5 M",
    "99 M iterations",
    "10 M dollars",
    
    # Technical identifiers, models, and letter designations
    "Model M keyboard",
    "Drive M:",
    "Section M",
    "Terminal M",
    "size M",
    "BMW M3",
    "Vitamin M",
    "Class M planet",
    "Route M",
    "Room 102 M",
])
def test_format_for_speech_preserves_non_vocative_uppercase_m(non_vocative_text):
    """Ensure measurement units and non-name uppercase 'M' instances remain unchanged."""
    result = config.format_for_speech(non_vocative_text)
    assert result == non_vocative_text
    assert "Em" not in result


def test_format_for_speech_empty_or_none():
    assert config.format_for_speech("") == ""
    assert config.format_for_speech(None) is None


def test_format_for_speech_custom_name():
    text = "Good morning Sam, your file is ready."
    res = config.format_for_speech(text, address_term="Sam", spoken_term="Sam")
    assert res == "Good morning Sam, your file is ready."


@pytest.mark.parametrize("edge_in,edge_out", [
    ("Wait, M! Don't close that.", "Wait, Em! Don't close that."),
    ("Okay M.", "Okay Em."),
    ("Welcome back M!", "Welcome back Em!"),
    ("Good night M", "Good night Em"),
    ("Goodbye M.", "Goodbye Em."),
    ("Hey M? Are you ready?", "Hey Em? Are you ready?"),
    ("M: Drive summary", "M: Drive summary"),
    ("Okay M / s unit", "Okay M / s unit"),
    ("Check A.M. schedule", "Check A.M. schedule"),
])
def test_format_for_speech_punctuation_and_farewell_edge_cases(edge_in, edge_out):
    assert config.format_for_speech(edge_in) == edge_out


# ---------------------------------------------------------------------------
# 2. Conversation Session Lifecycle & Exit Phrases
# ---------------------------------------------------------------------------

def test_conversation_session_timer_lifecycle():
    hud = HeadlessHUD()
    session = ConversationSession(window_duration=8.0, hud=hud)

    # Initial state
    assert session.active is False
    assert session.window_duration == 8.0

    # Start session
    session.start(duration=5.0)
    assert session.active is True
    assert hud.snapshot.state == HUDState.FOLLOW_UP
    assert hud.snapshot.countdown_seconds == 5.0

    # Tick with time remaining
    remaining = session.tick()
    assert remaining > 0.0

    # Simulate expiration by forcing end time to past
    session.window_end_time = 0.0
    rem_after = session.tick()
    assert rem_after == 0.0
    assert session.active is False
    assert hud.snapshot.state == HUDState.IDLE
    assert hud.snapshot.countdown_seconds == 0.0


@pytest.mark.parametrize("exit_phrase", [
    "that's all",
    "that is all",
    "thats all",
    "nothing else",
    "never mind",
    "nevermind",
    "cancel",
    "goodbye",
    "bye",
    "stop listening",
    "that's all thank you",
    "ok cancel that",
])
def test_conversation_exit_phrases_recognized(exit_phrase):
    assert is_conversation_exit_phrase(exit_phrase) is True


@pytest.mark.parametrize("non_exit_phrase", [
    "and save it in documents",
    "what time is it",
    "make that two hours",
    "open notepad",
    "type hello world in notepad",
    "what is today's date",
])
def test_conversation_non_exit_phrases_not_matched(non_exit_phrase):
    assert is_conversation_exit_phrase(non_exit_phrase) is False


# ---------------------------------------------------------------------------
# 3. Referent Extraction from Recent Actions
# ---------------------------------------------------------------------------

def test_extract_referents_from_file_creation():
    actions = [
        {"tool": "open_app", "args": {"app_name": "notepad"}},
        {"tool": "write_file", "args": {"filepath": r"C:\Users\User\Documents\groceries.txt"}},
    ]
    refs = extract_referents_from_actions(actions)
    assert refs.get("last_file") == r"C:\Users\User\Documents\groceries.txt"
    assert refs.get("last_app") == "notepad"


def test_extract_referents_from_move_or_rename():
    actions = [
        {"tool": "move_or_rename_file", "args": {"source_path": "old.txt", "destination_path": "new_archive.txt"}},
    ]
    refs = extract_referents_from_actions(actions)
    assert refs.get("last_file") == "old.txt"


def test_extract_referents_from_text_content():
    actions = [
        {"tool": "type_text", "args": {"expected_app": "notepad", "text": "Shopping list: milk, eggs"}},
    ]
    refs = extract_referents_from_actions(actions)
    assert refs.get("last_text") == "Shopping list: milk, eggs"
    assert refs.get("last_app") == "notepad"


def test_extract_referents_from_timer_duration():
    actions = [
        {"tool": "set_timer", "args": {"duration": 10, "unit": "minute"}},
    ]
    refs = extract_referents_from_actions(actions)
    assert refs.get("last_duration") == "10 minutes"


def test_extract_referents_url_folder_window_and_singular_plural_durations():
    actions = [
        {"tool": "list_dir", "args": {"dirpath": "Desktop"}},
        {"tool": "open_url", "args": {"url": "https://example.com"}},
        {"tool": "focus_window", "args": {"window_title": "Notepad"}},
        {"tool": "set_timer", "args": {"duration": 1, "unit": "minute", "label": "Tea"}},
    ]
    refs = extract_referents_from_actions(actions)
    assert refs.get("last_folder") == "Desktop"
    assert refs.get("last_url") == "https://example.com"
    assert refs.get("last_window") == "Notepad"
    assert refs.get("last_timer_label") == "Tea"
    assert refs.get("last_duration") == "1 minute"

    refs_plural = extract_referents_from_actions([{"tool": "set_timer", "args": {"duration": 5, "unit": "minutes"}}])
    assert refs_plural.get("last_duration") == "5 minutes"
    assert extract_referents_from_actions([{"tool": "broken", "args": None}]) == {}


# ---------------------------------------------------------------------------
# 4. Audio Pipeline & STT Error Logging
# ---------------------------------------------------------------------------

def test_stt_prepare_silence():
    zeros = np.zeros(16000, dtype=np.float32)
    prep = stt.prepare(zeros)
    assert len(prep) == 16000
    assert np.max(np.abs(prep)) == 0.0


def test_stt_prepare_normalizes_quiet_audio():
    quiet = np.array([-0.05, 0.02, 0.1, -0.08], dtype=np.float32)
    prep = stt.prepare(quiet, target_peak=0.90)
    assert np.max(np.abs(prep)) == pytest.approx(0.90, rel=1e-3)


def test_stt_prepare_does_not_overamplify_loud_audio():
    loud = np.array([-0.95, 0.5, 0.98, -0.2], dtype=np.float32)
    prep = stt.prepare(loud, target_peak=0.90)
    assert np.max(np.abs(prep)) <= 1.0


def test_stt_level_dc_signal():
    dc = np.full(16000, 0.25, dtype=np.float32)
    lvl = stt.level(dc)
    assert pytest.approx(lvl, rel=1e-2) == 0.25


def test_stt_offline_failure_writes_traceback_to_log(tmp_path, monkeypatch):
    """Verify that offline STT errors write full traceback to data/stt_errors.log and print a concise line."""
    log_file = tmp_path / "stt_errors.log"
    monkeypatch.setattr(config, "STT_ERROR_LOG", log_file)

    # Reset module-level error printed flag
    stt._OFFLINE_ERROR_PRINTED = False

    def mock_broken_offline(audio):
        raise OSError("[WinError 4551] An Application Control policy has blocked this file")

    def mock_google_success(audio):
        return "voice command recognized"

    monkeypatch.setattr(stt, "_transcribe_offline_whisper", mock_broken_offline)
    monkeypatch.setattr(stt, "_transcribe_google_speech", mock_google_success)

    audio_samples = np.random.uniform(-0.1, 0.1, 16000).astype(np.float32)
    text = stt.transcribe(audio_samples, engine="auto")

    assert text == "voice command recognized"
    assert log_file.exists()

    log_contents = log_file.read_text(encoding="utf-8")
    assert "WinError 4551" in log_contents
    assert "Traceback" in log_contents

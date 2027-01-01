"""Tests for pluggable TTS backends, rate/volume clamping, streaming, and stop controls."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

import config
from config import format_for_speech
from voice.tts import NullTTSBackend, Speaker, create_tts_backend, split_sentences


def test_split_sentences_preserves_decimals_and_initials():
    assert split_sentences("Done, M. Saved 3.5 MB to Desktop! Want anything else?") == [
        "Done, M.",
        "Saved 3.5 MB to Desktop!",
        "Want anything else?",
    ]
    assert split_sentences("Single phrase") == ["Single phrase"]
    assert split_sentences("") == []


def test_tts_factory_null_and_unsupported():
    backend = create_tts_backend("null")
    assert isinstance(backend, NullTTSBackend)
    backend.speak("hello")
    backend.stop()

    with pytest.raises(ValueError, match="Unsupported TTS engine"):
        create_tts_backend("nonexistent_tts_engine")


def test_speaker_rate_volume_clamping_and_injected_backend():
    spoken_items = []
    mock_backend = MagicMock()
    mock_backend.speak.side_effect = lambda t: spoken_items.append(t)

    spk = Speaker(rate=9999, volume=5.0, backend=mock_backend)
    assert spk.rate == 400
    assert spk.volume == 1.0

    spk_low = Speaker(rate=10, volume=-2.0, backend=mock_backend)
    assert spk_low.rate == 80
    assert spk_low.volume == 0.0

    spk.say("Done, M.")
    deadline = time.time() + 1.5
    while not spoken_items and time.time() < deadline:
        time.sleep(0.02)

    assert spoken_items == ["Done, Em."]
    spk.stop()
    mock_backend.stop.assert_called()


def test_speaker_streams_sentences_and_stop_resets_safely_for_next_utterance():
    spoken_items = []
    first_started = MagicMock()

    def slow_speak(text):
        spoken_items.append(text)
        if "First sentence" in text:
            time.sleep(0.15)

    mock_backend = MagicMock()
    mock_backend.speak.side_effect = slow_speak
    spk = Speaker(backend=mock_backend)

    # Stream two sentences and interrupt quickly -> stop discards queued tail
    spk.say("First sentence. Second sentence.")
    time.sleep(0.05)
    spk.stop()
    time.sleep(0.15)
    assert "Second sentence." not in spoken_items

    # Subsequent say() after stop() must NOT be dropped by stale stop_event
    spk.say("Fresh message.")
    deadline = time.time() + 1.5
    while "Fresh message." not in spoken_items and time.time() < deadline:
        time.sleep(0.02)
    assert "Fresh message." in spoken_items


def test_split_sentences_abbreviations_and_speaker_bounded_queue():
    assert split_sentences("Prof. Rao checked logs, etc. earlier. Now done.") == [
        "Prof. Rao checked logs, etc. earlier.",
        "Now done.",
    ]
    assert split_sentences("Use tools, e.g. Notepad. Ready?") == [
        "Use tools, e.g. Notepad.",
        "Ready?",
    ]

    mock_backend = MagicMock()
    spk = Speaker(backend=mock_backend)
    assert spk._queue.maxlen == 50
    spk.say(None)  # Non-string ignored cleanly
    spk.stop()

"""Tests for pluggable TTS backends, rate/volume clamping, streaming, and stop controls."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

import config
from voice.tts import NullTTSBackend, Speaker, create_tts_backend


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

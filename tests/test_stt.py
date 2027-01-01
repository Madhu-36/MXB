"""Unit tests for the stt (Speech-To-Text) module."""

from __future__ import annotations

import numpy as np
import pytest
from unittest.mock import patch, MagicMock

import stt


def test_level_zero():
    zeros = np.zeros(16000, dtype=np.float32)
    assert stt.level(zeros) == 0.0


def test_level_signal():
    # Constant 0.5 amplitude
    samples = np.full(16000, 0.5, dtype=np.float32)
    lvl = stt.level(samples)
    assert 0.49 <= lvl <= 0.51


def test_prepare_normalization():
    # Quiet signal with peak 0.1
    samples = np.array([-0.05, 0.0, 0.1, -0.1], dtype=np.float32)
    prepared = stt.prepare(samples, target_peak=0.90)
    assert np.max(np.abs(prepared)) == pytest.approx(0.90, rel=1e-3)


def test_prepare_empty():
    prepared = stt.prepare(np.zeros(0, dtype=np.float32))
    assert len(prepared) == 0


def test_transcribe_empty():
    assert stt.transcribe(np.zeros(0, dtype=np.float32)) == ""


def test_transcribe_google_fallback(monkeypatch):
    # Simulate offline engine failing and falling back to Google speech
    samples = np.random.uniform(-0.5, 0.5, 16000).astype(np.float32)

    def mock_offline(audio):
        raise OSError("[WinError 4551] Blocked")

    def mock_google(audio):
        return "open notepad"

    monkeypatch.setattr(stt, "_transcribe_offline_whisper", mock_offline)
    monkeypatch.setattr(stt, "_transcribe_google_speech", mock_google)

    text = stt.transcribe(samples, engine="auto")
    assert text == "open notepad"


def test_stt_prints_notice_once_with_accurate_reason_and_sanitizes_nan(monkeypatch, capsys):
    stt.reset_stt_state()
    nan_audio = np.array([np.nan, 0.2, -0.2, np.inf], dtype=np.float32)
    assert np.isfinite(stt.level(nan_audio))
    assert np.all(np.isfinite(stt.prepare(nan_audio)))

    samples = np.random.uniform(-0.5, 0.5, 16000).astype(np.float32)
    monkeypatch.setattr(stt, "_transcribe_offline_whisper", lambda a: (_ for _ in ()).throw(ModuleNotFoundError("No module named 'requests'")))
    monkeypatch.setattr(stt, "_transcribe_google_speech", lambda a: "what time is it")

    assert stt.transcribe(samples, engine="auto") == "what time is it"
    assert stt.transcribe(samples, engine="auto") == "what time is it"

    out = capsys.readouterr().out
    assert out.count("[STT Notice]") == 1
    assert "No module named 'requests'" in out
    assert "WinError 4551" not in out
    stt.reset_stt_state()


def test_parse_input_device_and_mic_test_cli():
    import config
    import mic_test

    assert config.parse_input_device(None) is None
    assert config.parse_input_device("   ") is None
    assert config.parse_input_device("2") == 2
    assert config.parse_input_device(0) == 0
    assert config.parse_input_device("USB Microphone") == "USB Microphone"

    with pytest.raises(ValueError, match="negative"):
        config.parse_input_device("-1")
    with pytest.raises(ValueError, match="boolean"):
        config.parse_input_device(True)

    args_list = mic_test.parse_args(["--list"])
    assert args_list.list is True

    args_custom = mic_test.parse_args(["--duration", "60", "--device", "1"])
    assert args_custom.duration == mic_test.MAX_TEST_DURATION_SEC
    assert args_custom.device == 1

    with patch("mic_test.list_audio_devices") as mock_list, \
         patch("mic_test.record_and_test") as mock_rec:
        mic_test.main(["--list"])
        mock_list.assert_called_once()
        mock_rec.assert_not_called()


def test_stt_prepare_clamps_target_peak_and_rejects_unknown_engine():
    samples = np.array([0.05, -0.05], dtype=np.float32)
    high = stt.prepare(samples, target_peak=5.0)
    assert np.max(np.abs(high)) <= 1.0

    low = stt.prepare(np.array([0.8, -0.8], dtype=np.float32), target_peak=-1.0)
    assert np.max(np.abs(low)) == pytest.approx(0.05, rel=1e-3)

    assert stt.transcribe(samples, engine="invalid_engine") == ""

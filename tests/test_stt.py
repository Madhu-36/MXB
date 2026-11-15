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

"""Unit tests for the Brain coordinator."""

from __future__ import annotations

from unittest.mock import MagicMock
from core.brain import Brain
from memory.store import Memory


def test_brain_empty_input(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    speaker = MagicMock()
    brain = Brain(memory=mem, speaker=speaker)

    res = brain.process("")
    assert res.reply == "I didn't catch that."
    speaker.say.assert_called_with("I didn't catch that.")


def test_brain_correction_applied(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    mem.set_correction("what is the hour", "what time is it")

    speaker = MagicMock()
    brain = Brain(memory=mem, speaker=speaker)

    res = brain.process("what is the hour")
    assert res.success is True
    assert "It's" in res.reply


def test_brain_routes_to_skills(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    speaker = MagicMock()
    brain = Brain(memory=mem, speaker=speaker)
    brain._llm_fallback_announced = True

    res = brain.process("help")
    assert res.success is True
    assert "Here's what I can do:" in res.reply
    speaker.say.assert_called_once_with(res.reply)

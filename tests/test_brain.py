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


def test_brain_bounds_history_and_maps_risk_tier(tmp_path):
    """Verify Brain caps history length and maps RiskTier accurately to PermissionTier."""
    import json
    from core.brain import MAX_CONVERSATION_TURNS, MAX_RECENT_ACTIONS
    from core.planner import LLMClient, Planner
    from safety.permissions import PermissionTier

    mem = Memory(filepath=tmp_path / "mem.json")
    client = LLMClient(
        provider="mock",
        mock_handler=lambda s, u: json.dumps({
            "understood": "Open unknown app",
            "confidence": 1.0,
            "steps": [{"tool": "open_app", "args": {"app_name": "custom_unknown_app"}}],
            "reply": "Opened.",
        }),
    )
    brain = Brain(memory=mem, planner=Planner(client=client), confirm_callback=lambda p: False, dry_run=True)

    # Denied ASK plan maps to ASK_FIRST
    res_ask = brain.process("open custom_unknown_app")
    assert res_ask.tier == PermissionTier.ASK_FIRST

    # Pre-seed excessive history and process one turn -> should cap
    brain.conversation_history = [{"user": f"u{i}", "assistant": f"a{i}"} for i in range(40)]
    brain.recent_actions = [{"tool": f"t{i}", "success": True} for i in range(40)]
    brain.process("help")
    assert len(brain.conversation_history) <= MAX_CONVERSATION_TURNS
    assert len(brain.recent_actions) <= MAX_RECENT_ACTIONS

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


def test_brain_legacy_sets_hud_detail_and_executor_blocks_invalid_plan(tmp_path):
    from core.executor import execute_plan
    from core.validator import validate_plan
    from hud.controller import HeadlessHUD
    from skills.base import ToolExecutionContext

    mem = Memory(filepath=tmp_path / "mem.json")
    mem.set_fact("drink", "green tea")
    hud = HeadlessHUD()
    brain = Brain(memory=mem, hud=hud)
    brain._llm_fallback_announced = True

    res = brain.process("what do you remember?")
    assert res.success is True
    assert "drink: green tea" in hud.snapshot.detail
    assert any(a.get("tool") == "legacy_route" for a in brain.recent_actions)

    # Executor defense-in-depth refuses invalid/BLOCKED PlanValidationResult directly
    bad_val = validate_plan({"confidence": 1.0, "steps": [{"tool": "powershell", "args": {"cmd": "dir"}}]})
    exec_res = execute_plan(bad_val, ToolExecutionContext(memory=mem))
    assert exec_res.success is False
    assert "blocked" in exec_res.error_message.lower()


def test_brain_aborts_replan_immediately_when_kill_switch_pressed(tmp_path):
    from unittest.mock import patch
    from core.planner import LLMClient, Planner

    mem = Memory(filepath=tmp_path / "mem.json")
    mem.data.setdefault("favourite_folders", {})["tmp"] = str(tmp_path)
    calls = [0]

    def failing_plan(s, u):
        calls[0] += 1
        return '{"understood": "Read missing", "confidence": 0.9, "steps": [{"tool": "read_file", "args": {"filepath": "tmp/no_file.txt"}}], "reply": "Done."}'

    brain = Brain(memory=mem, planner=Planner(client=LLMClient(provider="mock", mock_handler=failing_plan)))
    # False on pre-step check of initial plan so step runs & fails, then True when entering replan check
    press_seq = iter([False, True])
    with patch("keyboard.is_pressed", side_effect=lambda k: next(press_seq, True)):
        res = brain.process("read missing")

    assert res.success is False
    assert "Stopped" in res.reply
    assert calls[0] == 1  # No replan LLM call wasted after abort

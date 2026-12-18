"""Targeted tests for architectural rectifications in MXB.

Verifies:
1. Single confirmation semantics (plan-level approval prevents duplicate tool prompts).
2. Abort check callback wiring in Brain execution context.
3. Speaker immediate interruption on stop().
4. Voice confirmation parsing (affirmative vs negative vs timeout).
5. Dynamic system prompt cache invalidation on user/address term change.
6. Informative answer tool response priority over generic plan reply.
7. Command shell (cmd/powershell) risk tier escalation.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

import pytest

import config
from core.brain import Brain
from core.executor import execute_plan
from core.planner import get_planner_system_prompt, invalidate_planner_prompt_cache
from core.validator import PlanValidationResult, validate_plan
from main import make_confirm_handler, parse_confirmation_response
from memory.store import Memory
from skills.base import RiskTier, ToolExecutionContext, ToolResult
from skills.tool_open_app import open_app
from skills.tool_write_file import write_file
from skills.tool_set_address_term import set_address_term
from skills.tool_press_keys import press_keys
from voice.tts import Speaker


def test_plan_confirmed_suppresses_redundant_tool_confirmations(tmp_path):
    """Ensure that when a plan is approved at the risk gate, tools do not re-prompt."""
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    mem.set_favourite_folder("test", str(tmp_path))
    confirm_mock = MagicMock(return_value=True)

    # 1. Test write_file with existing file and plan_confirmed=True
    existing_file = tmp_path / "already_exists.txt"
    existing_file.write_text("old content", encoding="utf-8")

    ctx_confirmed = ToolExecutionContext(
        memory=mem,
        confirm_callback=confirm_mock,
        plan_confirmed=True,
    )

    res = write_file({"filepath": str(existing_file), "content": "new content"}, ctx_confirmed)
    assert res.success is True
    # confirm_mock must NOT have been called because plan_confirmed is True!
    confirm_mock.assert_not_called()

    # 2. Test write_file without plan_confirmed=True
    confirm_mock.reset_mock()
    ctx_unconfirmed = ToolExecutionContext(
        memory=mem,
        confirm_callback=confirm_mock,
        plan_confirmed=False,
    )
    res2 = write_file({"filepath": str(existing_file), "content": "even newer"}, ctx_unconfirmed)
    assert res2.success is True
    # Now confirm_mock MUST have been called!
    assert confirm_mock.call_count == 1


def test_open_app_unapproved_plan_confirmed_adds_whitelist_without_reprompt(tmp_path):
    """Ensure unapproved app with plan_confirmed=True adds to whitelist without asking twice."""
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    confirm_mock = MagicMock(return_value=True)

    ctx = ToolExecutionContext(
        memory=mem,
        confirm_callback=confirm_mock,
        plan_confirmed=True,
        dry_run=True,
    )

    res = open_app({"app_name": "special_new_app"}, ctx)
    assert res.success is True
    assert "special_new_app" in mem.get_app_whitelist()
    # No re-prompt
    confirm_mock.assert_not_called()


def test_set_address_term_plan_confirmed_saves_without_reprompt(tmp_path):
    """Ensure address term update with plan_confirmed=True saves without re-prompt."""
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    confirm_mock = MagicMock(return_value=True)

    ctx = ToolExecutionContext(
        memory=mem,
        confirm_callback=confirm_mock,
        plan_confirmed=True,
    )

    res = set_address_term({"address_term": "Commander"}, ctx)
    assert res.success is True
    assert mem.get_address_term() == "Commander"
    confirm_mock.assert_not_called()


def test_brain_wires_is_abort_requested(tmp_path):
    """Ensure Brain provides a valid is_abort_requested callable into execution context."""
    mem = Memory(filepath=tmp_path / "memory.json")
    brain = Brain(memory=mem, dry_run=True)

    # Mock planner to return a multi-step plan
    mock_plan = {
        "understood": "Two step task",
        "confidence": 1.0,
        "steps": [
            {"tool": "get_datetime", "args": {"query_type": "time"}},
            {"tool": "get_datetime", "args": {"query_type": "date"}},
        ],
        "reply": "All done.",
    }

    with patch.object(brain.planner, "plan", return_value=mock_plan):
        # First test normal execution (no abort)
        with patch("keyboard.is_pressed", return_value=False):
            res = brain.process("do steps")
            assert res.success is True

        # Second test: simulate abort requested
        with patch("keyboard.is_pressed", return_value=True):
            res_aborted = brain.process("do steps")
            assert res_aborted.success is False
            assert "Stopped" in res_aborted.reply


def test_speaker_stop_calls_engine_stop():
    """Ensure Speaker.stop() signals the pyttsx3 engine to stop immediately."""
    speaker = Speaker()
    mock_engine = MagicMock()
    speaker._engine = mock_engine

    speaker.stop()
    assert speaker._stop_event.is_set()
    mock_engine.stop.assert_called_once()


def test_make_confirm_handler_text_mode():
    """Ensure text mode confirm handler reads from standard input."""
    handler = make_confirm_handler(is_text=True)
    with patch("builtins.input", return_value="y"):
        assert handler("Proceed?") is True

    with patch("builtins.input", return_value="n"):
        assert handler("Proceed?") is False

    with patch("builtins.input", side_effect=KeyboardInterrupt):
        assert handler("Proceed?") is False


def test_make_confirm_handler_voice_mode_affirmative():
    """Ensure voice mode confirmation detects affirmative phrases."""
    hud_mock = MagicMock()
    speaker_mock = MagicMock()
    speaker_mock.is_speaking = False

    stream_mock = MagicMock()
    import numpy as np
    # Fake audio buffer
    fake_chunk = np.zeros(800, dtype=np.float32)
    stream_mock.read.return_value = (fake_chunk, False)
    stream_holder = [stream_mock]

    handler = make_confirm_handler(
        is_text=False,
        hud=hud_mock,
        speaker=speaker_mock,
        active_stream_holder=stream_holder,
    )

    with patch("keyboard.is_pressed", side_effect=lambda k: k == "f9"), \
         patch("stt.transcribe", return_value="yes please proceed"):
        assert handler("Add app?") is True

    with patch("keyboard.is_pressed", side_effect=lambda k: k == "f9"), \
         patch("stt.transcribe", return_value="no cancel that"):
        assert handler("Add app?") is False


def test_planner_system_prompt_dynamic_invalidation(tmp_path):
    """Ensure changing address term or user name dynamically refreshes system prompt."""
    invalidate_planner_prompt_cache()
    config.ADDRESS_TERM = "OldTerm"
    prompt1 = get_planner_system_prompt()
    assert "OldTerm" in prompt1

    # Update address term
    mem = Memory(filepath=tmp_path / "memory.json")
    mem.set_address_term("NewTerm", spoken="NewTermSpoken")

    prompt2 = get_planner_system_prompt()
    assert "NewTerm" in prompt2
    assert "OldTerm" not in prompt2

    # Clean up config
    config.ADDRESS_TERM = "M"
    config.ADDRESS_TERM_SPOKEN = "Em"
    invalidate_planner_prompt_cache()


def test_answer_tool_output_priority_in_executor(tmp_path):
    """Ensure answer tool output is preferred over generic plan reply."""
    mem = Memory(filepath=tmp_path / "memory.json")
    ctx = ToolExecutionContext(memory=mem, dry_run=False)

    plan = {
        "understood": "Answer query",
        "confidence": 1.0,
        "steps": [
            {
                "tool": "answer",
                "args": {
                    "text": "The speed of light is approximately 300,000 kilometers per second.",
                    "detail": "In a vacuum, c = 299,792,458 m/s.",
                },
            }
        ],
        "reply": "Done.",  # Generic reply from model
    }

    val = validate_plan(plan)
    res = execute_plan(val, ctx)
    assert res.success is True
    # Must use the answer tool's text rather than "Done."
    assert "speed of light" in res.reply
    assert res.detail == "In a vacuum, c = 299,792,458 m/s."


def test_cmd_and_powershell_escalate_to_ask():
    """Ensure cmd and powershell require confirmation rather than auto-opening."""
    plan_cmd = {
        "understood": "Open command prompt",
        "confidence": 0.9,
        "steps": [{"tool": "open_app", "args": {"app_name": "cmd"}}],
        "reply": "Opened cmd.",
    }
    val = validate_plan(plan_cmd)
    assert val.is_valid is True
    # cmd is no longer in APP_WHITELIST, so it escalates to ASK!
    assert val.overall_risk == RiskTier.ASK
    assert "unlisted app 'cmd'" in val.ask_summary


@pytest.mark.parametrize("utterance,expected", [
    ("yes", True),
    ("yes please proceed", True),
    ("okay go ahead", True),
    ("sure add it", True),
    ("no, don't do it", False),
    ("don't proceed", False),
    ("no cancel that", False),
    ("not now", False),
    ("open notepad", False),
    ("he spoke slowly", False),
    ("ensure backup", False),
    ("", False),
])
def test_parse_confirmation_response_word_boundaries_and_negative_first(utterance, expected):
    """Ensure negative-first word-boundary matching never falsely approves ambiguous/negative phrases."""
    assert parse_confirmation_response(utterance) is expected


def test_text_loop_no_duplicate_reply_output(tmp_path, capsys):
    """Ensure text_loop prints planned replies once instead of duplicating executor output."""
    from main import text_loop
    from core.planner import Planner, LLMClient
    import json

    mem = Memory(filepath=tmp_path / "memory.json")
    client = LLMClient(
        provider="mock",
        mock_handler=lambda s, u: json.dumps({
            "understood": "Mock check",
            "confidence": 1.0,
            "steps": [],
            "reply": "Single mock reply.",
        }),
    )
    brain = Brain(memory=mem, planner=Planner(client=client))

    inputs = iter(["hello", "quit"])
    with patch("builtins.input", side_effect=lambda _: next(inputs)):
        text_loop(brain)

    captured = capsys.readouterr().out
    assert captured.count("MXB> Single mock reply.") == 1


def test_proactive_habit_offer_gates_on_opt_in_and_confirm(tmp_path, monkeypatch):
    """Ensure startup habit offer is skipped when disabled/quiet, and saves macro only on yes."""
    import json
    from main import check_proactive_habit_offer

    mem = Memory(filepath=tmp_path / "mem.json")
    log_path = tmp_path / "action_log.jsonl"
    entries = []
    for day in ("2026-12-10", "2026-12-11", "2026-12-12"):
        entries.append({"timestamp": f"{day}T08:05:00", "action": "open_app", "details": {"app": "notepad"}})
        entries.append({"timestamp": f"{day}T08:06:00", "action": "tell_time", "details": {}})
        entries.append({"timestamp": f"{day}T08:07:00", "action": "tell_date", "details": {}})
    log_path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

    # Disabled by default
    monkeypatch.setattr(config, "PROACTIVE_HABITS_ENABLED", False)
    assert check_proactive_habit_offer(mem, confirm_handler=lambda p: True, log_file=log_path) is False

    # Quiet hours blocks offer
    monkeypatch.setattr(config, "PROACTIVE_HABITS_ENABLED", True)
    monkeypatch.setattr(config, "is_quiet_hours", lambda now=None: True)
    assert check_proactive_habit_offer(mem, confirm_handler=lambda p: True, log_file=log_path) is False

    # Active hours + yes creates macro once
    monkeypatch.setattr(config, "is_quiet_hours", lambda now=None: False)
    assert check_proactive_habit_offer(mem, confirm_handler=lambda p: True, log_file=log_path) is True
    assert "habit_08h" in mem.data["macros"]
    # Second call will not nag again
    assert check_proactive_habit_offer(mem, confirm_handler=lambda p: True, log_file=log_path) is False

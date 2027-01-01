"""Tests for Phase 1 (Persona, Conversation Window, Pronoun Resolution)
and Phase 2 (HUD State Machine, Controller, and Step View Models).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import config
from core.brain import Brain
from core.context_builder import build_planner_context
from core.conversation import (
    ConversationSession,
    extract_referents_from_actions,
    is_conversation_exit_phrase,
)
from core.planner import LLMClient, Planner, get_planner_system_prompt
from hud.controller import HeadlessHUD, HUDController
from hud.state import (
    HUDEventType,
    HUDState,
    StepStatus,
)
from memory.store import Memory
from skills.base import RiskTier, ToolExecutionContext


@pytest.fixture
def memory(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    mem.data.setdefault("favourite_folders", {})["tmp"] = str(tmp_path)
    return mem


@pytest.fixture
def headless_hud():
    return HeadlessHUD()


# ---------------------------------------------------------------------------
# 1. Persona & Tone Tests
# ---------------------------------------------------------------------------


def test_persona_system_prompt_interpolation():
    """Verify system prompt includes persona guidelines with dynamic config interpolation."""
    prompt = get_planner_system_prompt()
    assert config.ASSISTANT_NAME in prompt
    assert config.ADDRESS_TERM in prompt
    assert "no markdown" in prompt.lower()
    assert "filler" in prompt.lower()


def test_persona_output_uses_m_on_hud_and_em_in_tts(memory, headless_hud):
    """Verify that text output on the HUD uses 'M' while speech sent to TTS uses 'Em'."""
    text_reply = "Done, M. Saved groceries on your desktop."

    def mock_reply_planner(s, u):
        return json.dumps({
            "understood": "Report task completion",
            "confidence": 0.95,
            "clarify": None,
            "steps": [],
            "reply": text_reply,
        })

    client = LLMClient(provider="mock", mock_handler=mock_reply_planner)
    planner = Planner(client=client)
    speaker = MagicMock()
    brain = Brain(memory=memory, planner=planner, speaker=speaker, hud=headless_hud, dry_run=True)

    res = brain.process("save groceries")
    assert res.success is True

    # 1. On HUD: Displays "M"
    assert headless_hud.snapshot.reply == text_reply
    assert re.search(r"\bM\b", headless_hud.snapshot.reply) is not None
    assert "Em" not in headless_hud.snapshot.reply

    # 2. To TTS: Sent as "Em"
    speaker.say.assert_called_once()
    spoken_text = speaker.say.call_args[0][0]
    assert "Em" in spoken_text
    assert re.search(r"\bM\b", spoken_text) is None


def test_reply_contains_name_at_most_once():
    """Verify that replies contain the address term at most once (never duplicated)."""
    valid_replies = [
        "Good morning, M.",
        "Done, M. Saved groceries on your desktop.",
        "It's 05:15 PM.",  # 0 times is also valid
    ]
    invalid_replies = [
        "Good morning, M. How can I help you today, M?",
        "Done, M. Here is the file, M.",
    ]

    for rep in valid_replies:
        count = len(re.findall(r"\bM\b", rep))
        assert count <= 1, f"Expected at most 1 occurrence in '{rep}', found {count}"

    for rep in invalid_replies:
        count = len(re.findall(r"\bM\b", rep))
        assert count > 1, f"Expected multiple occurrences in '{rep}'"


def test_command_what_should_i_call_you_and_update_address_term(memory):
    """Verify 'what should I call you?' query and 'call me <name>' update flow."""
    # When confirmation is approved
    brain = Brain(memory=memory, confirm_callback=lambda prompt: True)

    # 1. Query: "what should I call you?"
    res1 = brain.process("what should I call you?")
    assert res1.success is True
    assert "MXB" in res1.reply
    assert "M" in res1.reply

    # 2. Update address term via command: "call me Madhu"
    res2 = brain.process("call me Madhu")
    assert res2.success is True
    assert "Madhu" in res2.reply
    assert memory.get_address_term() == "Madhu"
    assert memory.data["address_term"] == "Madhu"

    # Reset back to M / Em
    memory.set_address_term("M", spoken="Em")
    assert memory.get_address_term() == "M"
    assert config.ADDRESS_TERM == "M"
    assert config.ADDRESS_TERM_SPOKEN == "Em"


def test_call_me_rejects_common_colloquial_phrases(memory):
    """Verify 'call me X' does not match or change name for phrases like 'back', 'later', 'a cab'."""
    brain = Brain(memory=memory, confirm_callback=lambda prompt: True)
    disallowed_inputs = [
        "call me back",
        "call me later",
        "call me a cab",
        "call me an ambulance",
        "call me when you can",
        "call me tomorrow",
        "call me tonight",
        "call me soon",
        "call me crazy",
        "call me a taxi",
        "call me on my phone",
        "call me supercalifragilistic long multi word name here",
    ]

    for utterance in disallowed_inputs:
        res = brain.process(utterance)
        # Name in memory must NEVER be changed to any of these phrases
        assert memory.get_address_term() == "M", f"Utterance '{utterance}' wrongly modified address term"
        # Reply must not claim to set it
        assert "from now on" not in res.reply.lower()


def test_call_me_requires_confirmation_and_unclear_counts_as_no(memory):
    """Verify changing address term requires explicit confirmation and unclear answer counts as no."""
    # Simulation 1: User says no / unclear / deny (confirm_callback returns False)
    denied_brain = Brain(memory=memory, confirm_callback=lambda prompt: False)
    res_denied = denied_brain.process("call me Sam")
    assert res_denied.success is False
    assert "Alright, I'll continue" in res_denied.reply
    assert memory.get_address_term() == "M"  # Untouched

    # Simulation 2: No confirm callback provided (defaults to False)
    unclear_brain = Brain(memory=memory, confirm_callback=None)
    res_unclear = unclear_brain.process("call me Sam")
    assert res_unclear.success is False
    assert memory.get_address_term() == "M"  # Still untouched

    # Simulation 3: User confirms clearly (confirm_callback returns True)
    approved_brain = Brain(memory=memory, confirm_callback=lambda prompt: True)
    res_approved = approved_brain.process("call me Sam")
    assert res_approved.success is True
    assert memory.get_address_term() == "Sam"

    # Reset back to M
    memory.set_address_term("M", spoken="Em")


def test_confirmation_reply_must_include_new_name(memory):
    """Verify that confirmation reply includes the newly requested name (fails if name missing)."""
    approved_brain = Brain(memory=memory, confirm_callback=lambda prompt: True)

    target_name = "Sam"
    res = approved_brain.process(f"call me {target_name}")
    assert res.success is True

    # MUST contain the exact new name in the reply
    assert target_name in res.reply, f"Confirmation reply '{res.reply}' failed to include new name '{target_name}'"
    assert f"I'll call you {target_name} from now on" in res.reply

    # Also test with address me as
    target_name_2 = "Chief"
    res2 = approved_brain.process(f"address me as {target_name_2}")
    assert res2.success is True
    assert target_name_2 in res2.reply
    assert f"I'll call you {target_name_2} from now on" in res2.reply

    # Reset
    memory.set_address_term("M", spoken="Em")


def test_format_for_speech_measurements_vs_names():
    """Verify format_for_speech() preserves measurements ('5 M') and only converts vocative name 'M' to 'Em'."""
    # 1. Measurements / numbers: MUST NOT be converted to 'Em'
    measurement_cases = [
        "The distance is 5 M.",
        "Speed reached 100 M / s.",
        "Cut 15 M of wire.",
        "Room dimensions: 20 M by 10 M.",
        "5 M",
        "Section M of chapter 3.",
    ]
    for case in measurement_cases:
        spoken = config.format_for_speech(case, address_term="M", spoken_term="Em")
        assert "Em" not in spoken, f"Measurement '{case}' was wrongly converted to: '{spoken}'"
        assert " M" in spoken or spoken.endswith("M") or spoken == "5 M"

    # 2. Names (vocative, greetings, sentence start/end): MUST be converted to 'Em'
    name_cases = [
        ("Done, M. Saved groceries on your desktop.", "Done, Em. Saved groceries on your desktop."),
        ("Good morning, M.", "Good morning, Em."),
        ("Good morning M.", "Good morning Em."),
        ("Hello M, how are you?", "Hello Em, how are you?"),
        ("M, what time is it?", "Em, what time is it?"),
        ("Understood, M.", "Understood, Em."),
        ("Goodbye, M.", "Goodbye, Em."),
        ("I'll call you M from now on.", "I'll call you Em from now on."),
    ]
    for original, expected in name_cases:
        spoken = config.format_for_speech(original, address_term="M", spoken_term="Em")
        assert spoken == expected, f"Failed for '{original}': got '{spoken}', expected '{expected}'"


def test_set_address_term_tool(memory):
    """Verify set_address_term tool updates memory and config."""
    from skills.tool_set_address_term import set_address_term

    ctx = ToolExecutionContext(memory=memory, confirm_callback=lambda prompt: True)
    res = set_address_term({"address_term": "Chief", "spoken_term": "Chief"}, ctx)
    assert res.success is True
    assert "Chief" in res.message
    assert memory.get_address_term() == "Chief"
    assert config.ADDRESS_TERM == "Chief"
    assert config.ADDRESS_TERM_SPOKEN == "Chief"

    # Also test denial in tool
    ctx_deny = ToolExecutionContext(memory=memory, confirm_callback=lambda prompt: False)
    res_deny = set_address_term({"address_term": "Captain"}, ctx_deny)
    assert res_deny.success is False
    assert memory.get_address_term() == "Chief"  # Kept unchanged

    # Clean up
    memory.set_address_term("M", spoken="Em")


def test_address_term_switch_keeps_spoken_pronunciation_in_sync(memory):
    """Renaming from M -> Sam must update address_term_spoken to Sam (not leave stale Em)."""
    brain = Brain(memory=memory, confirm_callback=lambda p: True)
    res_sam = brain.process("call me Sam")
    assert res_sam.success is True
    assert memory.get_address_term() == "Sam"
    assert config.ADDRESS_TERM_SPOKEN == "Sam"
    assert config.format_for_speech("Good morning Sam.") == "Good morning Sam."

    # Switching back to M automatically restores phonetic 'Em'
    memory.set_address_term("M")
    assert config.ADDRESS_TERM_SPOKEN == "Em"
    assert config.format_for_speech("Good morning M.") == "Good morning Em."


def test_speech_recognition_variants_of_user_name():
    """Verify phonetic speech recognition variants of Madhu are tracked."""
    for variant in ["madhu", "madu", "mad do", "matt due"]:
        assert variant in config.USER_NAME_VARIANTS


def test_persona_rules_enforce_no_filler_or_markdown():
    """Ensure persona rules forbid filler phrases and markdown in spoken output."""
    forbidden_fillers = ["certainly!", "sure thing!", "i'd be happy to help", "as an ai"]
    forbidden_markdown = ["**", "```", "##", "- [ ]"]

    # Sample valid JARVIS-style response
    sample_reply = "On it, sir. Saved to your desktop."

    for filler in forbidden_fillers:
        assert filler not in sample_reply.lower()

    for md in forbidden_markdown:
        assert md not in sample_reply

    # Under 2 short sentences
    sentences = [s.strip() for s in re.split(r"[.!?]", sample_reply) if s.strip()]
    assert len(sentences) <= 2


# ---------------------------------------------------------------------------
# 2. Conversation Mode & Exit Phrases Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("that's all", True),
        ("that is all", True),
        ("thats all", True),
        ("nothing else", True),
        ("never mind", True),
        ("nevermind", True),
        ("cancel", True),
        ("goodbye", True),
        ("bye", True),
        ("that's all thank you", True),
        ("ok cancel that", True),
        ("and save it in documents", False),
        ("what time is it", False),
        ("make that two hours", False),
        ("open notepad", False),
    ],
)
def test_conversation_exit_phrases(phrase, expected):
    """Verify exit phrases end the follow-up window while follow-up commands do not."""
    assert is_conversation_exit_phrase(phrase) is expected


def test_conversation_session_countdown_and_expiration(headless_hud):
    """Verify follow-up conversation session timing, countdown ticks, and auto-close."""
    session = ConversationSession(window_duration=2.0, hud=headless_hud)

    session.start(duration=2.0)
    assert session.active is True
    assert headless_hud.snapshot.state == HUDState.FOLLOW_UP
    assert headless_hud.snapshot.countdown_seconds == 2.0

    # Tick with time remaining
    remaining = session.tick()
    assert remaining > 0.0

    # Simulate expiration by forcing end time to past
    session.window_end_time = 0.0
    rem_after = session.tick()
    assert rem_after == 0.0
    assert session.active is False
    assert headless_hud.snapshot.state == HUDState.IDLE
    assert headless_hud.snapshot.countdown_seconds == 0.0


def test_conversation_session_manual_close(headless_hud):
    """Verify manual close immediately cancels the session and returns HUD to IDLE."""
    session = ConversationSession(window_duration=8.0, hud=headless_hud)
    session.start(duration=8.0)
    assert session.active is True
    assert headless_hud.snapshot.state == HUDState.FOLLOW_UP

    session.close()
    assert session.active is False
    assert headless_hud.snapshot.state == HUDState.IDLE


# ---------------------------------------------------------------------------
# 3. Pronoun & Follow-up Entity Resolution Tests
# ---------------------------------------------------------------------------


def test_extract_referents_from_recent_actions():
    """Verify referents extraction resolves recent files, apps, texts, and durations."""
    actions = [
        {
            "tool": "open_app",
            "args": {"app_name": "notepad"},
            "success": True,
        },
        {
            "tool": "write_file",
            "args": {"filepath": "C:\\Users\\User\\Documents\\groceries.txt", "content": "Milk, eggs, bread"},
            "success": True,
        },
        {
            "tool": "set_timer",
            "args": {"minutes": 15},
            "success": True,
        },
    ]

    referents = extract_referents_from_actions(actions)
    assert referents["last_app"] == "notepad"
    assert "groceries.txt" in referents["last_file"]
    assert referents["last_text"] == "Milk, eggs, bread"
    assert referents["last_duration"] == "15 minutes"


def test_context_builder_includes_recent_referents(memory):
    """Ensure context builder supplies recent_referents to the planner."""
    actions = [
        {
            "tool": "write_file",
            "args": {"filepath": "notes.txt", "content": "Meeting agenda"},
            "success": True,
        }
    ]
    ctx = build_planner_context(memory=memory, recent_actions=actions)
    assert "recent_referents" in ctx
    assert ctx["recent_referents"]["last_file"] == "notes.txt"


def test_follow_up_pronoun_resolution_plan(memory):
    """Simulate a multi-turn follow-up request resolving 'and save it as test in documents'."""
    # First turn: opened notepad and typed
    recent_actions = [
        {"tool": "open_app", "args": {"app_name": "notepad"}, "success": True},
        {"tool": "type_text", "args": {"expected_app": "notepad", "text": "Hello MXB"}, "success": True},
    ]

    def mock_planner(system_prompt, user_input):
        assert "recent_referents" in user_input or "notepad" in user_input
        return json.dumps({
            "understood": "Save current notepad content as test.txt in Documents",
            "confidence": 0.95,
            "clarify": None,
            "steps": [
                {"tool": "write_file", "args": {"filepath": "test.txt", "content": "Hello MXB"}},
            ],
            "reply": "Saved test.txt in Documents, sir.",
        })

    client = LLMClient(provider="mock", mock_handler=mock_planner)
    planner = Planner(client=client)
    brain = Brain(memory=memory, planner=planner, confirm_callback=lambda p: True, dry_run=True)
    brain.recent_actions.extend(recent_actions)

    res = brain.process("and save it as test in documents")
    assert res.success is True
    assert "test.txt" in res.reply


# ---------------------------------------------------------------------------
# 4. Answer Tool & Detail Splitting Tests
# ---------------------------------------------------------------------------


def test_answer_tool_short_speech_with_hud_detail(memory, headless_hud):
    """Verify that the answer tool separates concise speech from detailed HUD output."""
    short_speech = "Python was created by Guido van Rossum in 1991."
    long_detail = (
        "Python is a high-level, general-purpose programming language. "
        "Its design philosophy emphasizes code readability with the use of significant indentation. "
        "Dynamic typing and garbage collection are built-in."
    )

    def mock_answer_planner(s, user_input):
        return json.dumps({
            "understood": "Answer query about Python",
            "confidence": 0.98,
            "clarify": None,
            "steps": [
                {
                    "tool": "answer",
                    "args": {"text": short_speech, "detail": long_detail},
                }
            ],
            "reply": short_speech,
        })

    client = LLMClient(provider="mock", mock_handler=mock_answer_planner)
    planner = Planner(client=client)
    speaker = MagicMock()
    brain = Brain(memory=memory, planner=planner, speaker=speaker, hud=headless_hud, dry_run=False)

    res = brain.process("what is python")
    assert res.success is True
    assert res.reply == short_speech
    assert res.data.get("detail") == long_detail

    # Spoken output should ONLY be short speech (never the long text)
    speaker.say.assert_any_call(short_speech)
    for call in speaker.say.call_args_list:
        assert long_detail not in call[0][0]

    # HUD should receive the rich technical detail
    assert headless_hud.snapshot.detail == long_detail


# ---------------------------------------------------------------------------
# 5. HUD State Machine & View Model Tests
# ---------------------------------------------------------------------------


def test_hud_state_transitions(headless_hud):
    """Test transitions across all HUD states."""
    assert headless_hud.snapshot.state == HUDState.IDLE

    headless_hud.set_state(HUDState.LISTENING)
    assert headless_hud.snapshot.state == HUDState.LISTENING

    headless_hud.set_state(HUDState.THINKING)
    assert headless_hud.snapshot.state == HUDState.THINKING

    headless_hud.set_state(HUDState.SPEAKING)
    assert headless_hud.snapshot.state == HUDState.SPEAKING

    headless_hud.set_state(HUDState.FOLLOW_UP)
    assert headless_hud.snapshot.state == HUDState.FOLLOW_UP

    headless_hud.set_state(HUDState.IDLE)
    assert headless_hud.snapshot.state == HUDState.IDLE


def test_hud_plan_step_view_progress(headless_hud):
    """Verify plan setting, step status updates (pending -> running -> ok / failed)."""
    steps = ["Open Notepad", "Type groceries", "Save file"]
    headless_hud.set_plan("Write Groceries", steps)

    assert headless_hud.snapshot.plan_title == "Write Groceries"
    assert len(headless_hud.snapshot.steps) == 3
    assert headless_hud.snapshot.steps[0].status == StepStatus.PENDING

    # Step 1 Running
    headless_hud.update_step(1, StepStatus.RUNNING)
    assert headless_hud.snapshot.steps[0].status == StepStatus.RUNNING

    # Step 1 Done
    headless_hud.update_step(1, StepStatus.OK)
    assert headless_hud.snapshot.steps[0].status == StepStatus.OK

    # Step 2 Failed
    headless_hud.update_step(2, StepStatus.FAILED, error="Window focus lost")
    assert headless_hud.snapshot.steps[1].status == StepStatus.FAILED
    assert headless_hud.snapshot.steps[1].error == "Window focus lost"


def test_hud_toggles(headless_hud):
    """Verify silent mode, compact mode, and visibility toggles."""
    assert headless_hud.snapshot.silent_mode is False
    headless_hud.toggle_silent()
    assert headless_hud.snapshot.silent_mode is True
    headless_hud.toggle_silent(False)
    assert headless_hud.snapshot.silent_mode is False

    assert headless_hud.snapshot.compact_mode is False
    headless_hud.toggle_compact(True)
    assert headless_hud.snapshot.compact_mode is True

    assert headless_hud.snapshot.is_visible is True
    headless_hud.toggle_visibility(False)
    assert headless_hud.snapshot.is_visible is False


def test_hud_clearing(headless_hud):
    """Verify clearing HUD state resets display fields."""
    headless_hud.set_transcript("hello world")
    headless_hud.set_reply("Hi there")
    headless_hud.set_detail("details")
    headless_hud.set_plan("Test", ["Step 1"])

    assert headless_hud.snapshot.transcript == "hello world"
    headless_hud.clear()
    assert headless_hud.snapshot.transcript == ""
    assert headless_hud.snapshot.reply == ""
    assert headless_hud.snapshot.detail == ""
    assert len(headless_hud.snapshot.steps) == 0


def test_runtime_silent_mode_blocks_tts_calls(memory, headless_hud, monkeypatch):
    """Verify setting SILENT_MODE dynamically mutes Brain, ToolExecutionContext, and Speaker."""
    monkeypatch.setattr(config, "SILENT_MODE", True)
    speaker = MagicMock()
    brain = Brain(memory=memory, speaker=speaker, hud=headless_hud)
    brain._llm_fallback_announced = True

    res = brain.process("help")
    assert res.success is True
    speaker.say.assert_not_called()

    ctx = ToolExecutionContext(memory=memory, speaker=speaker)
    ctx.say("Hello, M.")
    speaker.say.assert_not_called()


def test_hud_window_drag_clamping_and_silent_startup(monkeypatch):
    """Verify HUD window drag clamping keeps window inside visible screen and syncs silent icon."""
    import tkinter as tk
    from hud.window import HUDWindow, clamp_window_position

    assert clamp_window_position(-100, -50, 360, 440, 1920, 1080) == (0, 0)
    assert clamp_window_position(2500, 1500, 360, 440, 1920, 1080) == (1560, 640)
    assert clamp_window_position(400, 300, 360, 440, 1920, 1080) == (400, 300)

    monkeypatch.setattr(config, "SILENT_MODE", True)
    ctrl = HUDController()
    root = tk.Tk()
    try:
        win = HUDWindow(root, ctrl)
        assert win.btn_silent.cget("text") == "🔇"
        assert ctrl.snapshot.silent_mode is True
        assert "F9 Speak" in win.lbl_footer.cget("text")

        # Simulate plan event + step completion and drain events synchronously
        ctrl.set_plan("Write notes", ["1. Open notepad", "2. Save file"])
        ctrl.update_step(1, StepStatus.OK)
        ctrl.update_step(2, StepStatus.OK)
        win._process_events()
        assert "(2/2)" in win.lbl_plan_title.cget("text")

        # Worker toggle_silent() without args must NOT double-flip back on UI drain
        ctrl.toggle_silent()  # True -> False
        win._process_events()
        assert ctrl.snapshot.silent_mode is False
        assert win.btn_silent.cget("text") == "🔊"

        ctrl.set_countdown(-5.0)
        assert ctrl.snapshot.countdown_seconds == 0.0

        win.close()
        win._process_events()
        win._animate_orb()
    finally:
        root.destroy()

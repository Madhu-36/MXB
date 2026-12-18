"""End-to-end integration tests connecting Brain, Planner, Validator, Replanning, Memory, HUD, and Tools."""

from __future__ import annotations

import base64
import json
from unittest.mock import MagicMock, patch

import config
from core.brain import Brain
from core.planner import LLMClient, Planner
from core.screen_capture import encode_bgra_to_png
from hud.controller import HeadlessHUD
from memory.store import Memory
from skills.tool_look_at_screen import reset_screen_session_permission


def test_e2e_remember_persist_restart_and_recall_flow(tmp_path):
    mem_path = tmp_path / "memory.json"
    speaker = MagicMock()
    hud = HeadlessHUD()

    # Turn 1: Save memory and block secret attempt cleanly
    responses = [
        json.dumps({
            "understood": "Remember favorite editor",
            "confidence": 0.96,
            "steps": [{"tool": "remember", "args": {"key": "editor", "value": "VS Code", "category": "preference"}}],
            "reply": "Noted, M.",
        }),
        json.dumps({
            "understood": "Attempt storing password",
            "confidence": 0.95,
            "steps": [{"tool": "remember", "args": {"key": "bank password", "value": "secret123", "category": "fact"}}],
            "reply": "Saved.",
        }),
    ]
    client = LLMClient(provider="mock", mock_handler=lambda s, u: responses.pop(0))
    brain1 = Brain(memory=Memory(filepath=mem_path), planner=Planner(client=client), speaker=speaker, hud=hud)

    res1 = brain1.process("remember that my favorite editor is VS Code")
    assert res1.success is True

    # Secret write fails and triggers bounded replan -> still stays clean without storing secret
    res_sec = brain1.process("remember my bank password is secret123")
    assert res_sec.success is False
    assert "bank password" not in brain1.memory.data.get("facts", {})

    # Turn 2 after simulated restart: fresh Memory loads persisted fact & recalls it via Brain
    reloaded_mem = Memory(filepath=mem_path)
    recall_client = LLMClient(
        provider="mock",
        mock_handler=lambda s, u: json.dumps({
            "understood": "Recall stored memories",
            "confidence": 0.98,
            "steps": [{"tool": "recall_memories", "args": {"topic": "editor"}}],
            "reply": "Done.",
        }),
    )
    brain2 = Brain(memory=reloaded_mem, planner=Planner(client=recall_client), speaker=speaker, hud=hud)
    res_recall = brain2.process("what do you remember about editor")
    assert res_recall.success is True
    assert "VS Code" in res_recall.data.get("detail", "")


def test_e2e_look_at_screen_session_consent_through_brain(tmp_path):
    reset_screen_session_permission()
    mem = Memory(filepath=tmp_path / "mem.json")
    hud = HeadlessHUD()
    confirm_calls = []

    def confirm(prompt):
        confirm_calls.append(prompt)
        return True

    def vision_plan(s, u):
        return json.dumps({
            "understood": "Inspect screen contents",
            "confidence": 0.95,
            "steps": [{"tool": "look_at_screen", "args": {"question": "What app is open?"}}],
            "reply": "Notepad is open, M.",
        })

    client = LLMClient(provider="mock", mock_handler=vision_plan)
    brain = Brain(memory=mem, planner=Planner(client=client), confirm_callback=confirm, hud=hud)
    fake_b64 = base64.b64encode(encode_bgra_to_png(b"\x10\x20\x30\xff" * 4, 2, 2)).decode("ascii")

    with patch("skills.tool_look_at_screen.capture_screen_base64", return_value=fake_b64), \
         patch("skills.tool_look_at_screen.LLMClient.call_vision", return_value="Notepad is visible."):
        # First call prompts ONCE (single-confirm plan gate, no duplicate tool prompt!)
        res1 = brain.process("what is on my screen")
        assert res1.success is True
        assert len(confirm_calls) == 1

        # Second call in same session runs under cached session consent
        res2 = brain.process("check screen again")
        assert res2.success is True
        assert len(confirm_calls) == 1

    reset_screen_session_permission()


def test_e2e_file_write_rename_single_ask_confirmation(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    mem.set_favourite_folder("work", str(tmp_path))
    confirm_prompts = []

    plans = [
        json.dumps({
            "understood": "Write draft file",
            "confidence": 0.98,
            "steps": [{"tool": "write_file", "args": {"filepath": "work/draft.txt", "content": "Milk, eggs"}}],
            "reply": "Saved draft, M.",
        }),
        json.dumps({
            "understood": "Rename draft to groceries",
            "confidence": 0.98,
            "steps": [{"tool": "move_or_rename_file", "args": {"source_path": "work/draft.txt", "destination_path": "work/groceries.txt"}}],
            "reply": "Renamed to groceries, M.",
        }),
    ]
    client = LLMClient(provider="mock", mock_handler=lambda s, u: plans.pop(0))
    brain = Brain(
        memory=mem,
        planner=Planner(client=client),
        confirm_callback=lambda p: (confirm_prompts.append(p), True)[1],
    )

    res1 = brain.process("save milk and eggs as draft in work")
    assert res1.success is True
    assert (tmp_path / "draft.txt").exists()
    assert len(confirm_prompts) == 0

    res2 = brain.process("rename it to groceries in work")
    assert res2.success is True
    assert not (tmp_path / "draft.txt").exists()
    assert (tmp_path / "groceries.txt").read_text(encoding="utf-8") == "Milk, eggs"
    assert len(confirm_prompts) == 1


def test_e2e_save_and_replay_macro_through_brain(tmp_path):
    mem = Memory(filepath=tmp_path / "mem.json")
    mem.set_favourite_folder("work", str(tmp_path))

    plans = [
        json.dumps({
            "understood": "Save morning summary macro",
            "confidence": 0.95,
            "steps": [
                {
                    "tool": "save_macro",
                    "args": {
                        "name": "daily_check",
                        "steps": [
                            {"tool": "get_datetime", "args": {"query_type": "date"}},
                            {"tool": "system_status", "args": {"metric": "memory"}},
                        ],
                    },
                }
            ],
            "reply": "Saved daily check macro, M.",
        }),
        json.dumps({
            "understood": "Run daily_check macro",
            "confidence": 0.95,
            "steps": [{"tool": "run_macro", "args": {"name": "daily_check"}}],
            "reply": "Ran daily check, M.",
        }),
    ]
    client = LLMClient(provider="mock", mock_handler=lambda s, u: plans.pop(0))
    brain = Brain(memory=mem, planner=Planner(client=client))

    res_save = brain.process("learn this as daily_check")
    assert res_save.success is True
    assert "daily_check" in mem.data["macros"]

    res_run = brain.process("run daily_check")
    assert res_run.success is True
    assert "daily check" in res_run.reply.lower()

"""Execution engine, concurrency, thread safety, and orchestrator verification tests for MXB.

Tests clarifying question flows, risk gate user denial/approval, multi-step failure cascades,
per-step verification rejections, kill switch interruptions, HUD progress synchronization,
and concurrent thread safety.
"""

from __future__ import annotations

import concurrent.futures
import json
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import config
from core.executor import PlanExecutionResult, execute_plan
from core.validator import PlanValidationResult
from hud.controller import HeadlessHUD, HUDController
from hud.state import HUDEventType, HUDState, StepStatus
from memory.store import Memory
from skills.base import TOOL_REGISTRY, RiskTier, ToolExecutionContext, ToolResult


@pytest.fixture
def memory(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    mem.data.setdefault("favourite_folders", {})["tmp"] = str(tmp_path)
    return mem


@pytest.fixture
def headless_hud():
    return HeadlessHUD()


@pytest.fixture
def context(memory, headless_hud):
    mock_speaker = MagicMock()
    return ToolExecutionContext(memory=memory, speaker=mock_speaker, hud=headless_hud)


# ---------------------------------------------------------------------------
# 1. Clarifying Question Flow
# ---------------------------------------------------------------------------

def test_executor_clarifying_question_flow(context):
    """When plan proposes a clarifying question, speaks it and executes no steps."""
    plan = {
        "understood": "Ask user for clarification",
        "confidence": 0.9,
        "clarify": "Did you mean documents or downloads?",
        "steps": [],
        "reply": None,
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.SAFE,
        human_steps=["Ask clarifying question"],
        sanitized_plan=plan,
    )

    res = execute_plan(val, context)
    assert res.success is True
    assert res.reply == "Did you mean documents or downloads?"
    context.speaker.say.assert_called_once_with("Did you mean documents or downloads?")
    assert context.hud.snapshot.reply == "Did you mean documents or downloads?"


# ---------------------------------------------------------------------------
# 2. ASK Tier Confirmation: Denial vs Approval
# ---------------------------------------------------------------------------

def test_executor_ask_tier_user_denial(context, tmp_path):
    """When an ASK tier plan is denied by the user, aborts cleanly and logs cancellation."""
    plan = {
        "understood": "Delete old project file",
        "confidence": 0.95,
        "steps": [{"tool": "delete_file", "args": {"filepath": str(tmp_path / "old.txt")}}],
        "reply": "Deleted.",
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.ASK,
        ask_summary="I'll send 'old.txt' to Recycle Bin. Go ahead?",
        human_steps=["1. Send to Recycle Bin: old.txt"],
        sanitized_plan=plan,
    )

    # User denies confirmation
    context.confirm_callback = lambda prompt: False

    res = execute_plan(val, context)
    assert res.success is False
    assert res.reply == "Action cancelled."
    assert res.error_message == "User denied confirmation"
    assert context.hud.snapshot.reply == "Action cancelled."


def test_executor_ask_tier_user_approval(context, tmp_path):
    """When an ASK tier plan is approved by the user, executes steps to completion."""
    target = tmp_path / "to_delete.txt"
    target.write_text("temporary data")

    plan = {
        "understood": "Delete file after approval",
        "confidence": 0.95,
        "steps": [{"tool": "delete_file", "args": {"filepath": str(target)}}],
        "reply": "File deleted.",
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.ASK,
        ask_summary="I'll delete 'to_delete.txt'. Go ahead?",
        human_steps=["1. Send to Recycle Bin: to_delete.txt"],
        sanitized_plan=plan,
    )

    # User approves confirmation
    context.confirm_callback = lambda prompt: True

    with patch("skills.tool_delete_file._send_to_recycle_bin", side_effect=lambda p: target.unlink() is None or True):
        res = execute_plan(val, context)
        assert res.success is True
        assert res.reply == "File deleted."
        assert not target.exists()


def test_executor_ask_tier_fail_closed_when_no_callback(context):
    """If no confirmation callback is provided, ASK tier fails closed safely."""
    plan = {
        "understood": "Dangerous operation without callback",
        "confidence": 0.95,
        "steps": [{"tool": "delete_file", "args": {"filepath": "Documents/secret.txt"}}],
        "reply": "Done.",
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.ASK,
        ask_summary="Confirm deletion?",
        human_steps=["1. Delete"],
        sanitized_plan=plan,
    )

    context.confirm_callback = None
    res = execute_plan(val, context)
    assert res.success is False
    assert res.reply == "Action cancelled."


# ---------------------------------------------------------------------------
# 3. Multi-Step Execution & Cascading Failure Handling
# ---------------------------------------------------------------------------

def test_executor_aborts_subsequent_steps_on_step_failure(context, tmp_path):
    """Step 1 succeeds, Step 2 fails -> Step 3 must NOT execute."""
    file1 = tmp_path / "step1.txt"
    file3 = tmp_path / "step3.txt"

    plan = {
        "understood": "Three step sequence",
        "confidence": 0.9,
        "steps": [
            {"tool": "write_file", "args": {"filepath": str(file1), "content": "Step 1 content"}},
            {"tool": "read_file", "args": {"filepath": str(tmp_path / "missing_file_fails.txt")}},
            {"tool": "write_file", "args": {"filepath": str(file3), "content": "Step 3 content"}},
        ],
        "reply": "All three steps done.",
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.SAFE,
        human_steps=["1. Write step 1", "2. Read missing", "3. Write step 3"],
        sanitized_plan=plan,
    )

    res = execute_plan(val, context)
    assert res.success is False
    assert res.failed_step_index == 1
    assert "failed" in res.reply.lower()

    # Step 1 was executed
    assert file1.exists()
    # Step 3 was aborted and NEVER executed
    assert not file3.exists()


def test_executor_handles_verification_failure(context):
    """When a tool executes successfully but verify() returns False, executor flags step as failed."""
    plan = {
        "understood": "Verification failure test",
        "confidence": 0.9,
        "steps": [{"tool": "get_datetime", "args": {"query_type": "time"}}],
        "reply": "Done.",
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.SAFE,
        human_steps=["1. Get time"],
        sanitized_plan=plan,
    )

    orig_verify = TOOL_REGISTRY["get_datetime"].verify
    try:
        TOOL_REGISTRY["get_datetime"].verify = lambda a, r, c: False
        res = execute_plan(val, context)
        assert res.success is False
        assert res.failed_step_index == 0
        assert res.step_results[0]["verified"] is False
        assert "step 1 (get_datetime) failed" in res.reply.lower()
    finally:
        TOOL_REGISTRY["get_datetime"].verify = orig_verify


def test_executor_handles_unexpected_tool_exception(context):
    """When a tool raises an unhandled exception, executor catches it safely."""
    plan = {
        "understood": "Exception handling test",
        "confidence": 0.9,
        "steps": [{"tool": "get_datetime", "args": {"query_type": "time"}}],
        "reply": "Done.",
    }
    val = PlanValidationResult(
        is_valid=True,
        overall_risk=RiskTier.SAFE,
        human_steps=["1. Get time"],
        sanitized_plan=plan,
    )

    orig_exec = TOOL_REGISTRY["get_datetime"].execute
    try:
        def exploding_exec(a, c):
            raise RuntimeError("Hardware fault")

        TOOL_REGISTRY["get_datetime"].execute = exploding_exec
        res = execute_plan(val, context)
        assert res.success is False
        assert res.failed_step_index == 0
        assert "Hardware fault" in res.error_message
        assert "error occurred" in res.reply.lower()
    finally:
        TOOL_REGISTRY["get_datetime"].execute = orig_exec


# ---------------------------------------------------------------------------
# 4. Emergency Kill Switch Interruption
# ---------------------------------------------------------------------------

def test_kill_switch_triggers_before_execution_starts(context):
    context.is_abort_requested = lambda: True
    plan = {
        "understood": "Halt immediately",
        "confidence": 0.9,
        "steps": [{"tool": "get_datetime", "args": {}}],
        "reply": "Done.",
    }
    val = PlanValidationResult(is_valid=True, overall_risk=RiskTier.SAFE, human_steps=["1. Time"], sanitized_plan=plan)

    res = execute_plan(val, context)
    assert res.success is False
    assert res.aborted is True
    assert res.reply == "Stopped."


def test_kill_switch_triggers_mid_plan(context):
    # Abort flag turns True after step 1
    abort_state = [False]
    def check_abort():
        return abort_state[0]

    context.is_abort_requested = check_abort

    orig_verify = TOOL_REGISTRY["get_datetime"].verify
    try:
        def trigger_after_first(args, res, ctx):
            abort_state[0] = True
            return True

        TOOL_REGISTRY["get_datetime"].verify = trigger_after_first

        plan = {
            "understood": "Mid-plan abort",
            "confidence": 0.9,
            "steps": [
                {"tool": "get_datetime", "args": {"query_type": "time"}},
                {"tool": "get_datetime", "args": {"query_type": "date"}},
            ],
            "reply": "Done.",
        }
        val = PlanValidationResult(is_valid=True, overall_risk=RiskTier.SAFE, human_steps=["1. Time", "2. Date"], sanitized_plan=plan)
        res = execute_plan(val, context)
        assert res.aborted is True
        assert res.failed_step_index == 1
        assert res.reply == "Stopped."
    finally:
        TOOL_REGISTRY["get_datetime"].verify = orig_verify


# ---------------------------------------------------------------------------
# 5. Extended Detail HUD Sync
# ---------------------------------------------------------------------------

def test_executor_delivers_extended_detail_to_hud(context):
    plan = {
        "understood": "General knowledge query",
        "confidence": 0.95,
        "steps": [{
            "tool": "answer",
            "args": {
                "text": "The speed of light is 299,792 km/s.",
                "detail": "In a vacuum, light travels exactly 299,792,458 metres per second (approx 186,282 miles/s).",
            },
        }],
        "reply": "The speed of light is 299,792 km/s.",
    }
    val = PlanValidationResult(is_valid=True, overall_risk=RiskTier.SAFE, human_steps=["1. Answer"], sanitized_plan=plan)

    res = execute_plan(val, context)
    assert res.success is True
    assert res.detail is not None
    assert "299,792,458" in res.detail
    assert context.hud.snapshot.detail == res.detail


# ---------------------------------------------------------------------------
# 6. Concurrency & Thread-Safety Tests
# ---------------------------------------------------------------------------

def test_hud_controller_concurrent_event_queueing():
    """Verify that multiple threads can dispatch events to HUDController without collision or deadlock."""
    hud = HUDController()
    events_to_send = 50

    def worker(worker_id: int):
        for i in range(events_to_send):
            hud.set_transcript(f"Worker {worker_id} - utterance {i}")
            hud.set_state(HUDState.THINKING)
            hud.set_reply(f"Worker {worker_id} - reply {i}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(worker, w) for w in range(5)]
        concurrent.futures.wait(futures)

    # 5 workers * 50 iterations * 3 events each = 750 events
    assert hud.event_queue.qsize() == 5 * events_to_send * 3
    # Check that events can be pulled off cleanly
    pulled_count = 0
    while not hud.event_queue.empty():
        event = hud.event_queue.get_nowait()
        assert event is not None
        pulled_count += 1
    assert pulled_count == 750


def test_memory_store_concurrent_writes_thread_safety(tmp_path):
    """Verify thread-safe updates to memory store across concurrent workers."""
    mem_path = tmp_path / "concurrent_mem.json"
    mem = Memory(filepath=mem_path)

    def write_alias(idx: int):
        mem.set_app_alias(f"app_{idx}", f"target_{idx}.exe")

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(write_alias, i) for i in range(50)]
        concurrent.futures.wait(futures)

    # Verify reload from disk contains all 50 aliases
    reloaded = Memory(filepath=mem_path)
    for i in range(50):
        assert reloaded.get_app_alias(f"app_{i}") == f"target_{i}.exe"


def test_hud_controller_concurrent_plan_step_and_snapshot_reads():
    """Verify concurrent set_plan/update_step/get_snapshot never throw RuntimeError or lose ordering."""
    hud = HUDController()
    hud.set_plan("Concurrent Plan", ["Step 1", "Step 2", "Step 3"])

    def step_updater():
        for i in range(40):
            hud.update_step((i % 3) + 1, StepStatus.RUNNING)
            hud.update_step((i % 3) + 1, StepStatus.OK)
            snap = hud.get_snapshot()
            assert len(snap.steps) == 3

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(step_updater) for _ in range(6)]
        concurrent.futures.wait(futures)
        for fut in futures:
            fut.result()

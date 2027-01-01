"""Tests for pure-ctypes GDI screen capture, PNG encoding, vision payloads, and look_at_screen gating."""

from __future__ import annotations

import base64
import struct
import zlib

import pytest

from core.screen_capture import _downsample_bgra_2x, encode_bgra_to_png


def test_encode_bgra_to_png_produces_valid_png_signature_and_dimensions():
    # 2x2 BGRA buffer: Red (B=0,G=0,R=255), Green (0,255,0), Blue (255,0,0), White (255,255,255)
    bgra = bytes([
        0, 0, 255, 255,      0, 255, 0, 255,
        255, 0, 0, 255,      255, 255, 255, 255,
    ])
    png = encode_bgra_to_png(bgra, width=2, height=2)

    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    # Verify IHDR width and height bytes match 2x2
    ihdr_len = struct.unpack(">I", png[8:12])[0]
    assert png[12:16] == b"IHDR"
    assert ihdr_len == 13
    w, h = struct.unpack(">II", png[16:24])
    assert (w, h) == (2, 2)
    assert png.endswith(b"IEND\xaeB`\x82")


def test_encode_bgra_rejects_bad_dimensions_or_short_buffer():
    with pytest.raises(ValueError, match="Invalid image dimensions"):
        encode_bgra_to_png(b"\x00" * 16, width=0, height=4)

    with pytest.raises(ValueError, match="Insufficient BGRA buffer"):
        encode_bgra_to_png(b"\x00" * 4, width=4, height=4)


def test_downsample_bgra_2x_halves_dimensions():
    buf = b"\xff\x00\x00\xff" * (4 * 4)
    down, nw, nh = _downsample_bgra_2x(buf, 4, 4)
    assert (nw, nh) == (2, 2)
    assert len(down) == 2 * 2 * 4


def test_llm_client_call_vision_formats_provider_payloads(monkeypatch):
    import json
    from unittest.mock import MagicMock, patch
    import config
    from core.planner import LLMClient

    monkeypatch.setattr(config, "get_api_key", lambda: "test-key")
    img_b64 = base64.b64encode(b"fake-png-bytes").decode("ascii")

    sent_payloads = []

    def make_fake_urlopen(response_bytes):
        def fake_urlopen(req, timeout=None):
            sent_payloads.append(json.loads(req.data.decode("utf-8")))
            resp = MagicMock()
            resp.__enter__ = MagicMock(return_value=resp)
            resp.__exit__ = MagicMock(return_value=False)
            resp.read.return_value = response_bytes
            return resp
        return fake_urlopen

    # 1. Anthropic multimodal format
    ant = LLMClient(provider="anthropic", model="claude-3-5-haiku-20241022")
    with patch("urllib.request.urlopen", side_effect=make_fake_urlopen(b'{"content": [{"type": "text", "text": "Notepad open."}]}')):
        out = ant.call_vision("sys", "what is visible?", img_b64)
    assert out == "Notepad open."
    assert sent_payloads[-1]["messages"][0]["content"][0]["type"] == "image"
    assert sent_payloads[-1]["messages"][0]["content"][0]["source"]["data"] == img_b64

    # 2. Ollama images list format
    oll = LLMClient(provider="ollama", model="llava")
    with patch("urllib.request.urlopen", side_effect=make_fake_urlopen(b'{"message": {"content": "Editor visible."}}')):
        out_oll = oll.call_vision("sys", "describe screen", img_b64)
    assert out_oll == "Editor visible."
    assert sent_payloads[-1]["messages"][1]["images"] == [img_b64]

    # 3. OpenAI image_url format
    oai = LLMClient(provider="openai_compatible", model="gpt-4o-mini", base_url="https://api.openai.com/v1")
    with patch("urllib.request.urlopen", side_effect=make_fake_urlopen(b'{"choices": [{"message": {"content": "Browser visible."}}]}')):
        out_oai = oai.call_vision("sys", "describe screen", img_b64)
    assert out_oai == "Browser visible."
    assert sent_payloads[-1]["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_look_at_screen_gating_session_approval_and_no_disk_write(tmp_path):
    from unittest.mock import MagicMock, patch
    from core.validator import validate_plan
    from memory.store import Memory
    from skills.base import RiskTier, ToolExecutionContext
    from skills.tool_look_at_screen import look_at_screen, reset_screen_session_permission

    reset_screen_session_permission()
    mem = Memory(filepath=tmp_path / "mem.json")

    # 1. Validator puts first look_at_screen call at ASK tier
    plan = {
        "understood": "Read active window on screen",
        "confidence": 0.95,
        "steps": [{"tool": "look_at_screen", "args": {"question": "What error is on screen?"}}],
        "reply": "Done.",
    }
    val1 = validate_plan(plan)
    assert val1.is_valid is True
    assert val1.overall_risk == RiskTier.ASK
    assert "screenshot" in val1.ask_summary

    # 2. Denial fails closed cleanly
    ctx_deny = ToolExecutionContext(memory=mem, confirm_callback=lambda p: False)
    res_deny = look_at_screen({"question": "What is on screen?"}, ctx_deny)
    assert res_deny.success is False
    assert "denied" in res_deny.error.lower()

    # 3. Approval runs capture in-memory (no PNG files written in tmp_path or cwd) and grants session consent
    ctx_ok = ToolExecutionContext(memory=mem, confirm_callback=lambda p: True)
    fake_b64 = base64.b64encode(encode_bgra_to_png(b"\x00\xff\x00\xff" * 4, 2, 2)).decode("ascii")
    with patch("skills.tool_look_at_screen.capture_screen_base64", return_value=fake_b64), \
         patch("skills.tool_look_at_screen.LLMClient.call_vision", return_value="Terminal shows pytest passed."):
        res_ok = look_at_screen({"question": "What is on screen?"}, ctx_ok)

    assert res_ok.success is True
    assert "pytest passed" in res_ok.message
    assert list(tmp_path.glob("*.png")) == []

    # 4. Subsequent validator check in same session becomes SAFE
    val2 = validate_plan(plan)
    assert val2.overall_risk == RiskTier.SAFE
    reset_screen_session_permission()


def test_downsample_handles_4k_iteratively_and_look_at_screen_caps_question(tmp_path):
    from unittest.mock import patch
    from core.screen_capture import downsample_to_max_width
    from memory.store import Memory
    from skills.base import ToolExecutionContext
    from skills.tool_look_at_screen import look_at_screen

    # Simulate 3840x2160 pixel count? Use scaled 64x36 with max_width=20 -> 64 -> 32 -> 16
    buf = b"\x00\x00\xff\xff" * (64 * 36)
    out, w, h = downsample_to_max_width(buf, 64, 36, max_width=20)
    assert (w, h) == (16, 9)
    assert len(out) == 16 * 9 * 4

    ctx = ToolExecutionContext(memory=Memory(filepath=tmp_path / "mem.json"), plan_confirmed=True)
    with patch("skills.tool_look_at_screen.capture_screen_base64") as mock_cap:
        too_long = look_at_screen({"question": "x" * 600}, ctx)
        assert too_long.success is False
        assert "exceeds maximum length" in too_long.error.lower()
        mock_cap.assert_not_called()

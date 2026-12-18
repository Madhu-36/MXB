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

"""Resilience, error recovery, JSON repair, and fallback tests for the AI Planner pipeline.

Tests parsing torture cases, network error simulations (401, 429, 500, timeouts),
planner retry loops, Brain fallback routing, and context builder capping.
"""

from __future__ import annotations

import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

import config
from core.brain import Brain
from core.context_builder import build_planner_context
from core.planner import LLMClient, Planner, parse_planner_json
from memory.store import Memory
from skills.base import SkillResult


@pytest.fixture
def memory(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    mem.data.setdefault("favourite_folders", {})["tmp"] = str(tmp_path)
    return mem


# ---------------------------------------------------------------------------
# 1. JSON Parsing Torture Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw_input,expected_understood", [
    # 1. Clean JSON
    ('{"understood": "Say hello", "steps": []}', "Say hello"),
    # 2. Markdown fence lowercase
    ('```json\n{"understood": "Open calc", "steps": []}\n```', "Open calc"),
    # 3. Markdown fence uppercase
    ('```JSON\n{"understood": "Open notepad", "steps": []}\n```', "Open notepad"),
    # 4. Bare markdown fence
    ('```\n{"understood": "Check time", "steps": []}\n```', "Check time"),
    # 5. Preceding conversational prose
    ('Sure! Here is the plan you requested:\n{"understood": "Search web", "steps": []}', "Search web"),
    # 6. Trailing conversational prose
    ('{"understood": "Write note", "steps": []}\nLet me know if you need anything else!', "Write note"),
    # 7. Both preceding and trailing prose
    ('I will help with that.\n{"understood": "Compound task", "steps": []}\nExecuting now.', "Compound task"),
    # 8. Escaped quotes inside string values
    ('{"understood": "Type \\"hello world\\" into Notepad", "steps": []}', 'Type "hello world" into Notepad'),
    # 9. Multiple nested blocks
    ('Here is text ```json\n{"understood": "Deep block", "steps": []}\n``` and more text', "Deep block"),
])
def test_parse_planner_json_valid_and_repaired_variants(raw_input, expected_understood):
    parsed = parse_planner_json(raw_input)
    assert parsed is not None
    assert parsed["understood"] == expected_understood


@pytest.mark.parametrize("invalid_input", [
    "",
    "   ",
    "\n\t",
    "This is just normal English text with no JSON braces whatsoever.",
    "```json\nThis is not JSON inside code fences\n```",
    "{truncated json: missing closing brace",
    "<html><body>502 Bad Gateway</body></html>",
    "404 Not Found",
])
def test_parse_planner_json_invalid_inputs_return_none(invalid_input):
    assert parse_planner_json(invalid_input) is None


# ---------------------------------------------------------------------------
# 2. LLM Client Error Handling & Network Simulations
# ---------------------------------------------------------------------------

def test_llm_client_unsupported_provider():
    client = LLMClient(provider="unsupported_quantum_ai")
    with pytest.raises(ValueError, match="Unsupported LLM provider"):
        client.call("system", "user")


def test_llm_client_anthropic_missing_api_key(monkeypatch):
    monkeypatch.setattr(config, "get_api_key", lambda: "")
    client = LLMClient(provider="anthropic")
    with pytest.raises(ValueError, match="MXB_API_KEY environment variable is not set"):
        client.call("system", "user")


def test_llm_client_simulated_http_401(monkeypatch):
    monkeypatch.setattr(config, "get_api_key", lambda: "fake-key")
    client = LLMClient(provider="anthropic")

    error_response = io.BytesIO(b'{"error": {"message": "Invalid API key"}}')
    http_err = urllib.error.HTTPError("https://api.anthropic.com", 401, "Unauthorized", {}, error_response)

    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            client.call("system", "user")
        assert exc_info.value.code == 401


def test_llm_client_simulated_http_429_rate_limit(monkeypatch):
    monkeypatch.setattr(config, "get_api_key", lambda: "fake-key")
    client = LLMClient(provider="anthropic")

    error_response = io.BytesIO(b'{"error": {"message": "Rate limit exceeded"}}')
    http_err = urllib.error.HTTPError("https://api.anthropic.com", 429, "Too Many Requests", {}, error_response)

    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            client.call("system", "user")
        assert exc_info.value.code == 429


def test_llm_client_simulated_http_500_server_error(monkeypatch):
    monkeypatch.setattr(config, "get_api_key", lambda: "fake-key")
    client = LLMClient(provider="anthropic")

    error_response = io.BytesIO(b'{"error": {"message": "Internal server error"}}')
    http_err = urllib.error.HTTPError("https://api.anthropic.com", 500, "Internal Server Error", {}, error_response)

    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            client.call("system", "user")
        assert exc_info.value.code == 500


def test_llm_client_simulated_connection_refused():
    client = LLMClient(provider="ollama", base_url="http://127.0.0.1:9999")
    url_err = urllib.error.URLError("Connection refused")

    with patch("urllib.request.urlopen", side_effect=url_err):
        with pytest.raises(urllib.error.URLError):
            client.call("system", "user")


# ---------------------------------------------------------------------------
# 3. Planner Retry Loop Behavior
# ---------------------------------------------------------------------------

def test_planner_recovers_on_second_attempt():
    """First attempt outputs non-JSON commentary; retry outputs valid JSON plan."""
    responses = [
        "I am ready to help! What would you like me to do?",
        '{"understood": "Open calculator", "confidence": 0.95, "steps": [{"tool": "open_app", "args": {"app_name": "calc"}}], "reply": "Opened calculator."}',
    ]

    mock_client = LLMClient(provider="mock", mock_handler=lambda s, u: responses.pop(0))
    planner = Planner(client=mock_client)

    plan = planner.plan("open calculator", {})
    assert plan is not None
    assert plan["understood"] == "Open calculator"
    assert len(plan["steps"]) == 1


def test_planner_fails_gracefully_when_both_attempts_fail():
    """Both attempts return garbage text -> planner returns None."""
    responses = [
        "First attempt garbage non-json",
        "Second attempt still not json",
    ]

    mock_client = LLMClient(provider="mock", mock_handler=lambda s, u: responses.pop(0))
    planner = Planner(client=mock_client)

    plan = planner.plan("open calculator", {})
    assert plan is None


def test_planner_catches_network_exception_and_returns_none():
    def exploding_handler(s, u):
        raise urllib.error.URLError("DNS resolution failure")

    mock_client = LLMClient(provider="mock", mock_handler=exploding_handler)
    planner = Planner(client=mock_client)

    plan = planner.plan("what time is it", {})
    assert plan is None


# ---------------------------------------------------------------------------
# 4. Brain Fallback Routing to Legacy Regex Router
# ---------------------------------------------------------------------------

def test_brain_falls_back_to_legacy_router_when_planner_returns_none(memory):
    """When the LLM is unreachable, Brain must seamlessly use the fast regex router."""
    # Planner client returns None (unreachable LLM)
    mock_client = LLMClient(provider="mock", mock_handler=lambda s, u: "Invalid")
    planner = Planner(client=mock_client)
    speaker = MagicMock()

    brain = Brain(memory=memory, planner=planner, speaker=speaker, dry_run=True)

    # "what time is it" is supported by legacy router
    result = brain.process("what time is it")
    assert result.success is True
    assert "It's" in result.reply

    # Verified fallback was logged and announced
    assert brain._llm_fallback_announced is True


def test_brain_uses_llm_plan_when_available(memory):
    """When the LLM returns a valid plan, Brain executes it rather than using legacy router."""
    mock_plan = json.dumps({
        "understood": "Answer query",
        "confidence": 0.95,
        "steps": [{"tool": "answer", "args": {"text": "The capital of France is Paris."}}],
        "reply": "The capital of France is Paris.",
    })

    mock_client = LLMClient(provider="mock", mock_handler=lambda s, u: mock_plan)
    planner = Planner(client=mock_client)
    brain = Brain(memory=memory, planner=planner, dry_run=True)

    result = brain.process("what is the capital of France")
    assert result.success is True
    assert result.reply == "The capital of France is Paris."


# ---------------------------------------------------------------------------
# 5. Context Builder Windowing and Capping Tests
# ---------------------------------------------------------------------------

def test_context_builder_caps_conversation_to_last_six_turns(memory):
    history = [{"user": f"Query {i}", "assistant": f"Reply {i}"} for i in range(20)]
    ctx = build_planner_context(memory, conversation_history=history)

    assert len(ctx["recent_conversation"]) == 6
    assert ctx["recent_conversation"][0]["user"] == "Query 14"
    assert ctx["recent_conversation"][-1]["user"] == "Query 19"


def test_context_builder_caps_actions_to_last_five(memory):
    actions = [{"tool": f"tool_{i}", "status": "ok"} for i in range(15)]
    ctx = build_planner_context(memory, recent_actions=actions)

    assert len(ctx["recent_actions"]) == 5
    assert ctx["recent_actions"][0]["tool"] == "tool_10"
    assert ctx["recent_actions"][-1]["tool"] == "tool_14"


def test_context_builder_includes_all_available_tools_schema(memory):
    ctx = build_planner_context(memory)
    schemas = ctx.get("available_tools", [])
    tool_names = {s["name"] for s in schemas}
    assert "open_app" in tool_names
    assert "write_file" in tool_names
    assert "read_file" in tool_names
    assert "delete_file" in tool_names
    assert "move_or_rename_file" in tool_names
    assert "get_datetime" in tool_names
    assert "press_keys" in tool_names
    assert "type_text" in tool_names
    assert "clipboard_set" in tool_names
    assert "clipboard_get" in tool_names


def test_parse_planner_json_ignores_trailing_prose_with_braces_and_bom():
    """Ensure raw_decode handles trailing braces in prose and UTF-8 BOM prefixes cleanly."""
    raw = '\ufeffHere is plan: {"understood": "Open app", "steps": []} Note: {ignore me}'
    parsed = parse_planner_json(raw)
    assert parsed is not None
    assert parsed["understood"] == "Open app"


def test_openai_compatible_endpoint_normalization_and_empty_auth_omission(monkeypatch):
    """Ensure OpenAI URL doesn't duplicate /chat/completions and omits empty Bearer headers."""
    monkeypatch.setattr(config, "get_api_key", lambda: "")
    client = LLMClient(
        provider="openai_compatible",
        model="local-model",
        base_url="http://localhost:8080/v1/chat/completions",
    )

    fake_resp = MagicMock()
    fake_resp.__enter__ = MagicMock(return_value=fake_resp)
    fake_resp.__exit__ = MagicMock(return_value=False)
    fake_resp.read.return_value = b'{"choices": [{"message": {"content": "{\\"understood\\": \\"ok\\", \\"steps\\": []}"}}]}'

    captured_req = []

    def mock_urlopen(req, timeout=None):
        captured_req.append(req)
        return fake_resp

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        out = client.call("sys", "usr")

    assert "understood" in out
    assert captured_req[0].full_url == "http://localhost:8080/v1/chat/completions"
    assert "Authorization" not in captured_req[0].headers
    assert "authorization" not in {k.lower() for k in captured_req[0].headers}


def test_planner_replan_includes_failure_context_and_parses_recovery():
    """Ensure Planner.replan() sends failed step + error context and returns recovered plan."""
    captured_prompts = []

    def handler(sys_prompt, user_prompt):
        captured_prompts.append(user_prompt)
        return json.dumps({
            "understood": "Fallback to Desktop folder instead",
            "confidence": 0.9,
            "steps": [{"tool": "write_file", "args": {"filepath": "Desktop/out.txt", "content": "hi"}}],
            "reply": "Saved on your Desktop.",
        })

    client = LLMClient(provider="mock", mock_handler=handler)
    planner = Planner(client=client)

    failed_plan = {
        "understood": "Save to invalid",
        "steps": [{"tool": "read_file", "args": {"filepath": "missing.txt"}}],
    }
    recovery = planner.replan(
        transcript="save hi",
        failed_plan=failed_plan,
        failed_step_index=0,
        error_message="File not found: missing.txt",
        step_results=[{"step": 1, "tool": "read_file", "success": False, "error": "File not found"}],
        context_data={"active_window": "Desktop"},
        attempt=1,
    )

    assert recovery is not None
    assert recovery["steps"][0]["tool"] == "write_file"
    assert "File not found: missing.txt" in captured_prompts[0]
    assert "missing.txt" in captured_prompts[0]


def test_planner_prompt_includes_companion_tools_and_recovery_rules():
    from core.planner import get_planner_system_prompt, invalidate_planner_prompt_cache

    invalidate_planner_prompt_cache()
    prompt = get_planner_system_prompt()
    for tool_name in ("system_status", "look_at_screen", "morning_briefing", "recall_memories"):
        assert tool_name in prompt
    assert "replanning" in prompt.lower()
    assert "passive data" in prompt.lower()


def test_parse_planner_json_recovers_raw_newlines_in_string():
    raw = '{\n  "understood": "Answer user",\n  "confidence": 0.9,\n  "steps": [{"tool": "answer", "args": {"text": "Line 1\nLine 2"}}],\n  "reply": "Done."\n}'
    parsed = parse_planner_json(raw)
    assert parsed is not None
    assert parsed["steps"][0]["args"]["text"] == "Line 1\nLine 2"


def test_llm_client_rejects_unsafe_endpoint_schemes(monkeypatch):
    monkeypatch.setattr(config, "get_api_key", lambda: "fake-key")
    for prov, bad_url in (
        ("ollama", "file:///etc/passwd"),
        ("openai_compatible", "ftp://internal.host/v1"),
        ("anthropic", "javascript://alert(1)"),
    ):
        client = LLMClient(provider=prov, base_url=bad_url)
        with pytest.raises(ValueError, match="Unsafe or invalid LLM endpoint URL"):
            client.call("sys", "usr")

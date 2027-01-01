"""AI Planner with swappable LLM providers (Anthropic, Ollama, OpenAI-compatible).

Uses purely standard library urllib.request for network operations to prevent
Windows Smart App Control native binary blocks.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

import config
from safety.logger import log_action

# Cached system prompt and key
_SYSTEM_PROMPT_CACHE: str | None = None
_SYSTEM_PROMPT_CACHE_KEY: tuple[str, str, str, str] | None = None


def invalidate_planner_prompt_cache() -> None:
    """Invalidate cached planner system prompt to force reload on config change."""
    global _SYSTEM_PROMPT_CACHE, _SYSTEM_PROMPT_CACHE_KEY
    _SYSTEM_PROMPT_CACHE = None
    _SYSTEM_PROMPT_CACHE_KEY = None


def get_planner_system_prompt() -> str:
    """Load system prompt and persona guidelines with dynamic config interpolation."""
    global _SYSTEM_PROMPT_CACHE, _SYSTEM_PROMPT_CACHE_KEY
    current_key = (
        config.ASSISTANT_NAME,
        config.USER_NAME,
        config.ADDRESS_TERM,
        config.ADDRESS_TERM_SPOKEN,
    )
    if _SYSTEM_PROMPT_CACHE is None or _SYSTEM_PROMPT_CACHE_KEY != current_key:
        planner_file = config.PROMPTS_DIR / "planner.md"
        persona_file = config.PROMPTS_DIR / "persona.md"

        parts: list[str] = []
        if persona_file.exists():
            parts.append(persona_file.read_text(encoding="utf-8"))
        if planner_file.exists():
            parts.append(planner_file.read_text(encoding="utf-8"))

        combined = "\n\n---\n\n".join(parts) if parts else (
            "You are MXB's planner. You turn spoken requests into an executable JSON plan "
            "using ONLY the tools listed. Output JSON only."
        )
        _SYSTEM_PROMPT_CACHE = (
            combined.replace("{ASSISTANT_NAME}", config.ASSISTANT_NAME)
            .replace("{USER_NAME}", config.USER_NAME)
            .replace("{ADDRESS_TERM}", config.ADDRESS_TERM)
            .replace("{ADDRESS_TERM_SPOKEN}", config.ADDRESS_TERM_SPOKEN)
        )
        _SYSTEM_PROMPT_CACHE_KEY = current_key
    return _SYSTEM_PROMPT_CACHE


def parse_planner_json(raw_text: str) -> dict[str, Any] | None:
    """Extract and parse JSON object from model output text."""
    if not raw_text:
        return None

    cleaned = raw_text.lstrip("\ufeff").strip()

    # Fast path: valid top-level JSON object directly
    try:
        direct = json.loads(cleaned)
        if isinstance(direct, dict):
            return direct
    except json.JSONDecodeError:
        pass

    # Strip markdown code blocks (case-insensitive ```json / ```)
    if "```" in cleaned:
        match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.IGNORECASE | re.DOTALL)
        if match:
            cleaned = match.group(1).strip()
        else:
            cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    # Robust fallback: use JSONDecoder.raw_decode starting at any '{' (with strict=False fallback for literal newlines)
    for strict_mode in (True, False):
        decoder = json.JSONDecoder(strict=strict_mode)
        idx = cleaned.find("{")
        while idx != -1:
            try:
                obj, _ = decoder.raw_decode(cleaned[idx:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
            idx = cleaned.find("{", idx + 1)
    return None


def _validate_endpoint_url(url: str) -> str:
    """Ensure LLM API endpoint uses safe http:// or https:// scheme with valid host."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsafe or invalid LLM endpoint URL: {url!r}")
    return url.strip()


class LLMClient:
    """Standard-library HTTP client for LLM providers."""

    def __init__(
        self,
        provider: str = config.LLM_PROVIDER,
        model: str = config.LLM_MODEL,
        base_url: str = config.LLM_BASE_URL,
        timeout: float = config.LLM_TIMEOUT,
        mock_handler: Callable[[str, str], str] | None = None,
    ) -> None:
        self.provider = provider.lower()
        self.model = model
        self.base_url = base_url
        self.timeout = timeout
        self.mock_handler = mock_handler

    def call(self, system_prompt: str, user_content: str) -> str:
        """Dispatch query to selected provider and return raw text response."""
        if self.provider == "mock" or self.mock_handler is not None:
            if self.mock_handler:
                return self.mock_handler(system_prompt, user_content)
            return json.dumps({
                "understood": "Mock executed",
                "confidence": 1.0,
                "clarify": None,
                "steps": [],
                "reply": "Mock reply.",
            })

        if self.provider == "anthropic":
            return self._call_anthropic(system_prompt, user_content)
        elif self.provider == "ollama":
            return self._call_ollama(system_prompt, user_content)
        elif self.provider == "openai_compatible":
            return self._call_openai(system_prompt, user_content)
        else:
            raise ValueError(f"Unsupported LLM provider: '{self.provider}'")

    def call_vision(
        self,
        system_prompt: str,
        prompt: str,
        image_base64: str,
        media_type: str = "image/png",
    ) -> str:
        """Dispatch multimodal text+image query to selected vision-capable provider."""
        if self.provider == "mock" or self.mock_handler is not None:
            if self.mock_handler:
                return self.mock_handler(system_prompt, f"[VISION {len(image_base64)} b64] {prompt}")
            return "Screen inspection shows a mock desktop window."

        if self.provider == "anthropic":
            blocks: list[dict[str, Any]] = [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": image_base64,
                    },
                },
                {"type": "text", "text": prompt},
            ]
            return self._call_anthropic(system_prompt, blocks)
        elif self.provider == "ollama":
            return self._call_ollama(system_prompt, prompt, images=[image_base64])
        elif self.provider == "openai_compatible":
            oai_blocks: list[dict[str, Any]] = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{image_base64}"}},
            ]
            return self._call_openai(system_prompt, oai_blocks)
        else:
            raise ValueError(f"Unsupported LLM provider: '{self.provider}'")

    def _call_anthropic(self, system_prompt: str, user_content: str | list[dict[str, Any]]) -> str:
        """Call Anthropic Messages API via urllib.request."""
        api_key = config.get_api_key()
        if not api_key:
            raise ValueError("MXB_API_KEY environment variable is not set for Anthropic provider.")

        base = (self.base_url or "https://api.anthropic.com/v1/messages").rstrip("/")
        if base.endswith("/messages"):
            url = base
        elif base.endswith("/v1"):
            url = f"{base}/messages"
        elif "localhost" in base or "anthropic" in base:
            url = f"{base}/v1/messages"
        else:
            url = _validate_endpoint_url(base)
            if not url.endswith("/v1/messages"):
                url = "https://api.anthropic.com/v1/messages"
        url = _validate_endpoint_url(url)

        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "user-agent": "MXB-Assistant/1.0",
        }
        payload = {
            "model": self.model,
            "max_tokens": config.LLM_MAX_TOKENS,
            "system": system_prompt,
            "messages": [
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.0,
        }
        data_bytes = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")

        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            resp_body = resp.read().decode("utf-8")
            data = json.loads(resp_body)
            content_list = data.get("content", [])
            text_parts = [item.get("text", "") for item in content_list if item.get("type") == "text"]
            return "".join(text_parts).strip()

    def _call_ollama(
        self,
        system_prompt: str,
        user_content: str,
        images: list[str] | None = None,
    ) -> str:
        """Call local Ollama /api/chat endpoint."""
        url = _validate_endpoint_url(f"{self.base_url.rstrip('/')}/api/chat")
        headers = {"content-type": "application/json"}
        user_msg: dict[str, Any] = {"role": "user", "content": user_content}
        if images:
            user_msg["images"] = images
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                user_msg,
            ],
            "stream": False,
            "options": {"temperature": 0.0},
        }
        data_bytes = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")

        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            resp_body = resp.read().decode("utf-8")
            data = json.loads(resp_body)
            msg = data.get("message", {})
            return msg.get("content", "").strip()

    def _call_openai(self, system_prompt: str, user_content: str | list[dict[str, Any]]) -> str:
        """Call OpenAI-compatible completions endpoint."""
        api_key = config.get_api_key()
        base = self.base_url.rstrip("/")
        raw_url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        url = _validate_endpoint_url(raw_url)
        headers = {
            "content-type": "application/json",
        }
        if api_key:
            headers["authorization"] = f"Bearer {api_key}"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.0,
            "max_tokens": config.LLM_MAX_TOKENS,
        }
        data_bytes = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")

        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            resp_body = resp.read().decode("utf-8")
            data = json.loads(resp_body)
            choices = data.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "").strip()
            return ""


class Planner:
    """Turns user transcripts into structured, validated execution plans."""

    def __init__(self, client: LLMClient | None = None) -> None:
        self.client = client or LLMClient()
        self.system_prompt = get_planner_system_prompt()

    def _request_and_parse(self, system_prompt: str, user_prompt: str, log_label: str = "plan") -> dict[str, Any] | None:
        """Invoke LLM client with one automatic invalid-JSON retry."""
        try:
            raw_output = self.client.call(system_prompt, user_prompt)
        except Exception as exc:
            log_action("planner_llm_call_failed", {"error": str(exc), "provider": self.client.provider, "phase": log_label})
            return None

        plan_dict = parse_planner_json(raw_output)
        if plan_dict is None:
            log_action("planner_invalid_json_first_attempt", {"raw": raw_output[:300], "phase": log_label})
            retry_prompt = (
                f"{user_prompt}\n\n"
                "CRITICAL ERROR: Your previous response was not valid JSON. "
                "Respond with ONLY a raw valid JSON object matching the required schema. No prose, no markdown fences."
            )
            try:
                second_output = self.client.call(system_prompt, retry_prompt)
                plan_dict = parse_planner_json(second_output)
            except Exception as exc:
                log_action("planner_llm_retry_failed", {"error": str(exc), "phase": log_label})
                return None

        return plan_dict

    def plan(
        self,
        transcript: str,
        context_data: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Generate structured plan from user transcript and system context.

        Attempts LLM query with one automatic retry if output is invalid JSON.
        Returns parsed plan dictionary, or None if LLM is unreachable.
        """
        system_prompt = get_planner_system_prompt()
        user_prompt = (
            f"User spoken transcript: \"{transcript}\"\n\n"
            f"Context:\n{json.dumps(context_data, indent=2)}\n\n"
            "Produce your JSON plan now."
        )

        plan_dict = self._request_and_parse(system_prompt, user_prompt, log_label="plan")

        if plan_dict:
            log_action("planner_plan_generated", {
                "transcript": transcript,
                "understood": plan_dict.get("understood"),
                "confidence": plan_dict.get("confidence"),
                "step_count": len(plan_dict.get("steps", [])),
            })

        return plan_dict

    def replan(
        self,
        transcript: str,
        failed_plan: dict[str, Any],
        failed_step_index: int | None,
        error_message: str,
        step_results: list[dict[str, Any]],
        context_data: dict[str, Any],
        attempt: int = 1,
    ) -> dict[str, Any] | None:
        """Propose a recovery plan after a step execution or verification failure."""
        system_prompt = get_planner_system_prompt()
        failed_step = None
        steps = failed_plan.get("steps", [])
        if failed_step_index is not None and 0 <= failed_step_index < len(steps):
            failed_step = steps[failed_step_index]

        recovery_payload = {
            "attempt": attempt,
            "original_request": transcript,
            "failed_step_index": (failed_step_index + 1) if failed_step_index is not None else None,
            "failed_step": failed_step,
            "error_message": error_message,
            "completed_so_far": step_results,
        }
        user_prompt = (
            f"Original user request: \"{transcript}\"\n\n"
            f"Execution failure details:\n{json.dumps(recovery_payload, indent=2)}\n\n"
            f"Updated context:\n{json.dumps(context_data, indent=2)}\n\n"
            "Propose an alternative recovery plan (or clarify / stop safely with steps: []) as raw JSON."
        )

        new_plan = self._request_and_parse(system_prompt, user_prompt, log_label="replan")
        if new_plan:
            log_action("planner_replan_generated", {
                "attempt": attempt,
                "understood": new_plan.get("understood"),
                "step_count": len(new_plan.get("steps", [])),
            })
        return new_plan

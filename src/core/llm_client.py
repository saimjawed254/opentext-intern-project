"""Shared OpenAI-compatible HTTP client for strict JSON LLM calls."""

import json
import re
import socket
from typing import Any, Callable, TypeVar

import requests
import urllib3.util.connection

from src.core.config import Settings
from src.core.exceptions import LLMRequestError, LLMResponseError

T = TypeVar("T")
_CODE_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*\n(.*?)\n```\s*$", re.DOTALL | re.IGNORECASE)


def _enable_ipv4_only_dns() -> None:
    """Avoid multi-minute hangs when DNS returns unreachable IPv6 addresses before IPv4."""
    urllib3.util.connection.allowed_gai_family = lambda: socket.AF_INET


def parse_json_content(raw_text: str) -> Any:
    """Parse strict JSON from LLM text output, stripping outer markdown fences if present."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise LLMResponseError("LLM returned an empty response instead of JSON.")

    cleaned = raw_text.strip()
    fence_match = _CODE_FENCE_PATTERN.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        preview = cleaned[:250].replace("\n", " ")
        raise LLMResponseError(
            f"LLM output is not valid JSON ({exc.msg} at line {exc.lineno}, col {exc.colno}). "
            f"Response preview: {preview!r}"
        ) from exc


class LLMClient:
    """Lightweight client for OpenAI-compatible `/chat/completions` endpoints.

    Works with Google AI Studio (Gemini), Hugging Face Inference Providers,
    OpenRouter, or any local/hosted OpenAI-compatible server configured via `.env`.
    """

    def __init__(self, settings: Settings, session: requests.Session | None = None) -> None:
        self._settings = settings
        if session is None:
            _enable_ipv4_only_dns()
            self._session = requests.Session()
        else:
            self._session = session

    @property
    def endpoint_url(self) -> str:
        """Full chat completions endpoint URL."""
        return f"{self._settings.llm_base_url}/chat/completions"

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = True,
    ) -> Any:
        """Send a single chat completion request and return parsed JSON.

        Raises:
            LLMRequestError: On network, timeout, HTTP, or envelope format errors.
            LLMResponseError: When the model content cannot be parsed as JSON.
        """
        headers = {
            "Authorization": f"Bearer {self._settings.llm_api_key}",
            "Content-Type": "application/json",
            "Connection": "close",
        }
        payload: dict[str, Any] = {
            "model": self._settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self._settings.llm_temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self._settings.llm_reasoning_effort:
            payload["reasoning_effort"] = self._settings.llm_reasoning_effort

        connect_timeout = min(10, self._settings.llm_timeout_seconds)
        try:
            response = self._session.post(
                self.endpoint_url,
                headers=headers,
                json=payload,
                timeout=(connect_timeout, self._settings.llm_timeout_seconds),
            )
        except requests.Timeout as exc:
            raise LLMRequestError(
                f"LLM request timed out after {self._settings.llm_timeout_seconds}s "
                f"(model: {self._settings.llm_model})."
            ) from exc
        except requests.RequestException as exc:
            raise LLMRequestError(f"Network error calling LLM endpoint: {exc}") from exc

        if response.status_code >= 400:
            detail = _extract_http_error_detail(response)
            raise LLMRequestError(
                f"LLM API returned HTTP {response.status_code} "
                f"(model: {self._settings.llm_model}): {detail}"
            )

        content = _extract_message_content(response)
        return parse_json_content(content)

    def chat_validated_json(
        self,
        system_prompt: str,
        user_prompt: str,
        validator: Callable[[Any], T],
        max_retries: int = 1,
        json_mode: bool = True,
    ) -> T:
        """Request JSON from the LLM and retry with stricter error feedback on schema/JSON errors.

        Only retries `LLMResponseError` (malformed JSON or schema validation failure);
        network/HTTP/configuration `LLMRequestError` failures still surface immediately.
        """
        attempt_prompt = user_prompt
        for attempt in range(max_retries + 1):
            try:
                raw_response = self.chat_json(
                    system_prompt=system_prompt,
                    user_prompt=attempt_prompt,
                    json_mode=json_mode,
                )
                return validator(raw_response)
            except LLMResponseError as exc:
                if attempt >= max_retries:
                    raise
                attempt_prompt = (
                    f"{user_prompt}\n\n"
                    "RETRY WITH STRICTER INSTRUCTIONS:\n"
                    f"Your previous output failed JSON/schema validation with error: {exc}\n"
                    "Fix that exact violation and return ONLY a single valid JSON object "
                    "strictly matching the required schema, with NO markdown fences or extra text."
                )

        raise AssertionError("Unreachable")


def _extract_http_error_detail(response: requests.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, list) and body:
            body = body[0]
        if isinstance(body, dict):
            error_obj = body.get("error")
            if isinstance(error_obj, dict) and error_obj.get("message"):
                return str(error_obj["message"])
            if body.get("message"):
                return str(body["message"])
    except ValueError:
        pass
    text = response.text.strip()
    return text[:300] if text else "Unknown API error"


def _extract_message_content(response: requests.Response) -> str:
    try:
        body = response.json()
    except ValueError as exc:
        raise LLMRequestError("LLM API returned a non-JSON HTTP response envelope.") from exc

    choices = body.get("choices") if isinstance(body, dict) else None
    if not isinstance(choices, list) or not choices:
        raise LLMRequestError(f"LLM API response missing 'choices': {body!r}")

    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise LLMRequestError(f"LLM API choice missing text content: {choices[0]!r}")

    return content

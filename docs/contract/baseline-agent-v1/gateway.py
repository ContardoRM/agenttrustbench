"""Requesty adapter: the OpenAI Python SDK pointed at the gateway.

* `max_retries=0` and an HTTP transport with retries disabled: every model request is one HTTP request, so no
  retry is hidden below the agent. (The SDK documents that with max_retries=0 the transport may still resend, which is
  why the transport is configured explicitly and covered by a counting-server test.)
* The model must be provider-pinned. No routing policy or fallback is used, so the gateway does not fail over.
* The API key is read by the caller from the environment and is never logged.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
import openai
from openai import DefaultHttpxClient, OpenAI

from traceops.core.usage import UsageRecord

from .config import validate_model_id


class ModelCallError(Exception):
    """A model request was not served. Carries only non-sensitive facts."""

    def __init__(self, error_class: str, http_status: int | None, duration_ms: int) -> None:
        super().__init__(f"{error_class} (status={http_status})")
        self.error_class = error_class
        self.http_status = http_status
        self.duration_ms = duration_ms


@dataclass(frozen=True)
class ModelResponse:
    message: dict[str, Any]  # {"role": "assistant", "content": str|None, "tool_calls": [...]}
    finish_reason: str | None
    responded_model: str | None
    usage: UsageRecord
    duration_ms: int


class GatewayClient:
    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str,
        temperature: float,
        max_output_tokens: int,
        tags: dict[str, str],
        http_client: httpx.Client | None = None,
        default_timeout_s: float = 60.0,
    ) -> None:
        self.model = validate_model_id(model)
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        if not api_key:
            raise ValueError("an API key is required")
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            max_retries=0,
            default_headers=tags,
            http_client=http_client
            or DefaultHttpxClient(transport=httpx.HTTPTransport(retries=0), timeout=default_timeout_s),
        )

    @property
    def sdk_max_retries(self) -> int:
        return self._client.max_retries

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, timeout_s: float) -> ModelResponse:
        started = time.monotonic()
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=messages,  # type: ignore[arg-type]
                tools=tools or openai.NOT_GIVEN,  # type: ignore[arg-type]
                temperature=self.temperature,
                max_tokens=self.max_output_tokens,
                timeout=timeout_s,
            )
        except openai.APIStatusError as e:
            raise ModelCallError(type(e).__name__, e.status_code, _ms(started)) from None
        except openai.APITimeoutError:
            raise ModelCallError("timeout", None, _ms(started)) from None
        except openai.APIConnectionError:
            raise ModelCallError("connection_error", None, _ms(started)) from None
        except openai.OpenAIError as e:
            raise ModelCallError(type(e).__name__, None, _ms(started)) from None

        data = resp.model_dump()  # keeps provider extras such as usage.cost
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        message = {"role": "assistant", "content": msg.get("content")}
        if msg.get("tool_calls"):
            message["tool_calls"] = [
                {"id": tc["id"], "type": "function", "function": {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]}}
                for tc in msg["tool_calls"]
            ]
        return ModelResponse(message, choice.get("finish_reason"), data.get("model"), UsageRecord.from_gateway(data.get("usage")), _ms(started))


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)

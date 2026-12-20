"""The LLM boundary: one small interface, a scripted stand-in, and a real client."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from typing import Protocol

# One chat turn: {"role": "user" | "assistant", "content": "..."}
Message = dict[str, str]

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
MAX_TOKENS = 16_000
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    """The model call failed or returned nothing usable."""


class LLMClient(Protocol):
    def complete(self, system: str, messages: list[Message]) -> str:
        """Return the model's reply to ``messages`` under the ``system`` prompt."""
        ...


class ScriptedLLM:
    """Offline stand-in that returns the replies it is given and records every call."""

    def __init__(self, replies: Sequence[str] | Callable[[str, list[Message]], str]) -> None:
        self._replies = replies
        self.calls: list[tuple[str, list[Message]]] = []

    def complete(self, system: str, messages: list[Message]) -> str:
        self.calls.append((system, list(messages)))
        if callable(self._replies):
            return self._replies(system, messages)
        index = len(self.calls) - 1
        if index >= len(self._replies):
            raise LLMError(f"ScriptedLLM has no reply for call {index + 1}")
        return self._replies[index]


class AnthropicLLM:
    """Calls Claude through the official ``anthropic`` SDK; ``client`` lets tests inject a fake."""

    def __init__(
        self,
        model: str | None = None,
        effort: str | None = None,
        refusal_fallback: bool | None = None,
        client=None,
    ) -> None:
        try:
            import anthropic
        except ImportError as exc:
            raise LLMError(
                'the anthropic package is not installed; run: pip install -e ".[anthropic]"'
            ) from exc
        self._sdk = anthropic
        self._client = client if client is not None else anthropic.Anthropic()
        self.model = model or os.environ.get("TEXT2SQL_MODEL") or DEFAULT_MODEL
        self.effort = effort or os.environ.get("TEXT2SQL_EFFORT") or DEFAULT_EFFORT
        if refusal_fallback is None:
            refusal_fallback = os.environ.get("TEXT2SQL_REFUSAL_FALLBACK", "1") != "0"
        self.refusal_fallback = refusal_fallback

    def complete(self, system: str, messages: list[Message]) -> str:
        request = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": messages,
            "output_config": {"effort": self.effort},
        }
        if self.refusal_fallback:
            create = self._client.beta.messages.create
            request["betas"] = [_FALLBACK_BETA]
            request["fallbacks"] = "default"
        else:
            create = self._client.messages.create

        sdk = self._sdk
        try:
            response = create(**request)
        except sdk.AuthenticationError as exc:
            raise LLMError(
                "authentication failed; set ANTHROPIC_API_KEY or run `ant auth login`"
            ) from exc
        except sdk.RateLimitError as exc:
            raise LLMError("rate limited by the API after the SDK's retries") from exc
        except sdk.APIStatusError as exc:
            raise LLMError(f"API returned HTTP {exc.status_code}: {exc.message}") from exc
        except sdk.APIConnectionError as exc:
            raise LLMError(f"could not reach the API: {exc}") from exc

        if response.stop_reason == "refusal":
            raise LLMError("the model declined to answer this request")
        if response.stop_reason == "max_tokens":
            raise LLMError("the reply was cut off at max_tokens")
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text.strip():
            raise LLMError("the model returned no text")
        return text

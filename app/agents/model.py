"""The model adapter (Stage E): one small interface, a real model and a fake one.

Nothing else in the project knows which provider is used. Tests use FakeModel, so they
never need an API key or cost money.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.policy.config import DEFAULT_MODEL, MODEL_MAX_TOKENS

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"


class ModelError(Exception):
    """The model could not be reached or answered with an error."""


@dataclass(frozen=True)
class ModelReply:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class ModelClient(Protocol):
    name: str

    def complete(self, system: str, prompt: str) -> ModelReply: ...


class AnthropicModel:
    """Claude, through Anthropic's Messages API (plain HTTP, no extra package needed)."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        http: httpx.Client | None = None,
        max_tokens: int = MODEL_MAX_TOKENS,
    ) -> None:
        self.name = model
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=90.0)
        self._max_tokens = max_tokens

    def complete(self, system: str, prompt: str) -> ModelReply:
        try:
            response = self._http.post(
                ANTHROPIC_URL,
                headers={
                    "x-api-key": self._api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": self.name,
                    "max_tokens": self._max_tokens,
                    "system": system,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
        except httpx.HTTPError as exc:
            raise ModelError(f"could not reach the model: {type(exc).__name__}") from exc
        if response.status_code != 200:
            # The error body never contains the key, but keep it short anyway.
            raise ModelError(f"model answered {response.status_code}: {response.text[:300]}")
        body = response.json()
        text = "".join(part.get("text", "") for part in body.get("content", []))
        usage = body.get("usage", {})
        return ModelReply(
            text=text,
            model=body.get("model", self.name),
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
        )


@dataclass
class FakeModel:
    """Answers with prepared replies, in order, and remembers every prompt it was sent."""

    replies: list[str]
    name: str = "fake-model"
    prompts: list[str] = field(default_factory=list)
    on_call: Callable[[str], None] | None = None

    def complete(self, system: str, prompt: str) -> ModelReply:
        self.prompts.append(prompt)
        if self.on_call is not None:
            self.on_call(prompt)
        if not self.replies:
            raise ModelError("fake model has no replies left")
        return ModelReply(text=self.replies.pop(0), model=self.name, input_tokens=100)

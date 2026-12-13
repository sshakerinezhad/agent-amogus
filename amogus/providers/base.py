"""Provider interface and the canonical conversation types that cross it.

Every provider translates these types to and from its own API. Providers do
not retry on their own (the vendor SDK already does, with backoff) and never
swap models: the model under test is the subject of the experiment.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, Field

StopReason = Literal["end_turn", "tool_calls", "max_tokens", "refusal"]


class TokenUsage(BaseModel):
    """Token counts. ``total`` is what budgets charge: every token processed."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )

    def __iadd__(self, other: TokenUsage) -> TokenUsage:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        return self


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResult(BaseModel):
    tool_call_id: str
    content: str
    is_error: bool = False


class ToolDefinition(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema object


class Message(BaseModel):
    """One conversation turn.

    ``raw`` holds the provider's native assistant content (e.g. Anthropic
    content blocks including thinking blocks), which must be sent back
    unchanged on the next request. It is excluded from serialization.
    """

    role: Literal["user", "assistant", "tool_result"]
    content: str | None = None
    tool_calls: list[ToolCall] = []
    tool_results: list[ToolResult] = []
    raw: Any = Field(default=None, exclude=True)


class Response(BaseModel):
    content: str | None = None
    thinking: str = ""  # reasoning summary, if the provider returns one
    tool_calls: list[ToolCall] = []
    stop_reason: StopReason
    usage: TokenUsage
    raw: Any = Field(default=None, exclude=True)

    def as_message(self) -> Message:
        """The assistant turn to append to the conversation."""
        return Message(
            role="assistant", content=self.content, tool_calls=self.tool_calls, raw=self.raw
        )


class Provider(ABC):
    """One model behind one API.

    ``request_options`` are passed verbatim into each request (e.g. Anthropic
    ``thinking`` or ``output_config``); the vendor API validates them.
    """

    def __init__(
        self, model: str, request_options: dict[str, Any] | None = None, max_tokens: int = 16_000
    ) -> None:
        self.model = model
        self.request_options = dict(request_options or {})
        self.max_tokens = max_tokens

    @abstractmethod
    async def complete(
        self, system: str, messages: list[Message], tools: list[ToolDefinition]
    ) -> Response:
        """Send one request and return the normalized response."""

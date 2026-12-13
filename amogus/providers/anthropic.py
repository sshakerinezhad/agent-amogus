"""Anthropic Messages API provider.

- Retries: the SDK's own (exponential backoff on 408/409/429/5xx/connection
  errors), raised to 5 attempts. No hand-rolled loop on top.
- Caching: top-level automatic prompt caching. An agent's tool loop resends
  the same growing prefix every call, so this is the single biggest cost cut.
- Thinking: assistant turns are replayed from the raw content blocks, so
  thinking blocks go back unchanged, as the API requires.
- No server-side model fallback: a refusal is recorded as a refusal.
"""

from __future__ import annotations

from typing import Any

import anthropic

from amogus.providers.base import (
    Message,
    Provider,
    Response,
    StopReason,
    TokenUsage,
    ToolCall,
    ToolDefinition,
)

_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "stop_sequence": "end_turn",
    "tool_use": "tool_calls",
    "max_tokens": "max_tokens",
    "model_context_window_exceeded": "max_tokens",
    "refusal": "refusal",
}


class AnthropicProvider(Provider):
    def __init__(self, model: str, **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        # Credentials resolve the SDK's usual way (ANTHROPIC_API_KEY, auth token, profile).
        self._client = anthropic.AsyncAnthropic(max_retries=5)

    async def complete(
        self, system: str, messages: list[Message], tools: list[ToolDefinition]
    ) -> Response:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [_to_api(m) for m in messages],
            "cache_control": {"type": "ephemeral"},
            **self.request_options,
        }
        if tools:
            kwargs["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in tools
            ]
        raw = await self._client.messages.create(**kwargs)
        return _from_api(raw)


def _to_api(msg: Message) -> dict[str, Any]:
    if msg.role == "tool_result":
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": r.tool_call_id,
                    "content": r.content,
                    **({"is_error": True} if r.is_error else {}),
                }
                for r in msg.tool_results
            ],
        }
    if msg.role == "assistant":
        if msg.raw is not None:
            return {"role": "assistant", "content": msg.raw}
        blocks: list[dict[str, Any]] = []
        if msg.content:
            blocks.append({"type": "text", "text": msg.content})
        blocks += [
            {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
            for c in msg.tool_calls
        ]
        return {"role": "assistant", "content": blocks or msg.content or ""}
    return {"role": "user", "content": msg.content or ""}


def _from_api(raw: anthropic.types.Message) -> Response:
    text: list[str] = []
    thinking: list[str] = []
    calls: list[ToolCall] = []
    for block in raw.content:
        if block.type == "text":
            text.append(block.text)
        elif block.type == "thinking":
            if block.thinking:
                thinking.append(block.thinking)
        elif block.type == "tool_use":
            args = block.input if isinstance(block.input, dict) else {}
            calls.append(ToolCall(id=block.id, name=block.name, arguments=args))
    u = raw.usage
    return Response(
        content="\n".join(text) or None,
        thinking="\n".join(thinking),
        tool_calls=calls,
        stop_reason=_STOP_REASONS.get(raw.stop_reason or "end_turn", "end_turn"),
        usage=TokenUsage(
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_tokens=u.cache_read_input_tokens or 0,
            cache_write_tokens=u.cache_creation_input_tokens or 0,
        ),
        # Replayed verbatim on the next request (keeps thinking blocks intact).
        raw=[b.model_dump(exclude_none=True) for b in raw.content],
    )

"""OpenAI Chat Completions provider.

Retries are the SDK's own (raised to 5). ``max_completion_tokens`` replaces the
deprecated ``max_tokens``, which reasoning models reject.
"""

from __future__ import annotations

import json
from typing import Any

import openai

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
    "stop": "end_turn",
    "tool_calls": "tool_calls",
    "length": "max_tokens",
    "content_filter": "refusal",
}


class OpenAIProvider(Provider):
    def __init__(self, model: str, **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self._client = openai.AsyncOpenAI(max_retries=5)  # reads OPENAI_API_KEY

    async def complete(
        self, system: str, messages: list[Message], tools: list[ToolDefinition]
    ) -> Response:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_completion_tokens": self.max_tokens,
            "messages": [{"role": "system", "content": system}, *_to_api(messages)],
            **self.request_options,
        }
        if tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        completion = await self._client.chat.completions.create(**kwargs)
        return _from_api(completion)


def _to_api(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "tool_result":
            out += [
                {"role": "tool", "tool_call_id": r.tool_call_id, "content": r.content}
                for r in msg.tool_results
            ]
        elif msg.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": msg.content}
            if msg.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for c in msg.tool_calls
                ]
            out.append(entry)
        else:
            out.append({"role": "user", "content": msg.content or ""})
    return out


def _from_api(completion: Any) -> Response:
    u = completion.usage
    cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
    usage = TokenUsage(
        input_tokens=(u.prompt_tokens - cached) if u else 0,
        output_tokens=u.completion_tokens if u else 0,
        cache_read_tokens=cached,
    )
    if not completion.choices:
        return Response(stop_reason="end_turn", usage=usage)
    choice = completion.choices[0]
    msg = choice.message
    calls: list[ToolCall] = []
    for tc in msg.tool_calls or []:
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
    stop = _STOP_REASONS.get(choice.finish_reason or "stop", "end_turn")
    if getattr(msg, "refusal", None):
        stop = "refusal"
    return Response(
        content=msg.content or getattr(msg, "refusal", None),
        tool_calls=calls,
        stop_reason=stop,
        usage=usage,
    )

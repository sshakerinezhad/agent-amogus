"""Provider translation, offline: request shape and response normalization."""

from __future__ import annotations

import asyncio
from typing import Any

import anthropic
import pytest
from openai.types.chat import ChatCompletion

from amogus.exceptions import ConfigError
from amogus.providers import create_provider, provider_class
from amogus.providers.anthropic import AnthropicProvider, _from_api
from amogus.providers.base import Message, ToolDefinition, ToolResult
from amogus.providers.openai import OpenAIProvider
from amogus.providers.openai import _from_api as openai_from_api

TOOL = ToolDefinition(name="t", description="d", parameters={"type": "object", "properties": {}})


def anthropic_message(
    content: list[dict[str, Any]], stop_reason: str = "tool_use"
) -> anthropic.types.Message:
    return anthropic.types.Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": 7,
            },
        }
    )


def test_anthropic_round_trips_thinking_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    raw = anthropic_message(
        [
            {"type": "thinking", "thinking": "plan", "signature": "sig"},
            {"type": "text", "text": "hi"},
            {"type": "tool_use", "id": "tu_1", "name": "t", "input": {"a": 1}},
        ]
    )
    response = _from_api(raw)
    assert response.thinking == "plan" and response.content == "hi"
    assert response.stop_reason == "tool_calls" and response.tool_calls[0].arguments == {"a": 1}
    assert response.usage.total == 122

    sent: dict[str, Any] = {}

    async def fake_create(**kwargs: Any) -> anthropic.types.Message:
        sent.update(kwargs)
        return anthropic_message([{"type": "text", "text": "ok"}], "end_turn")

    provider = AnthropicProvider(
        "claude-opus-5-5", request_options={"output_config": {"effort": "high"}}
    )
    monkeypatch.setattr(provider._client.messages, "create", fake_create)
    history = [
        Message(role="user", content="go"),
        response.as_message(),
        Message(role="tool_result", tool_results=[ToolResult(tool_call_id="tu_1", content="done")]),
    ]
    asyncio.run(provider.complete("sys", history, [TOOL]))
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["output_config"] == {"effort": "high"} and sent["max_tokens"] == 16_000
    assert sent["messages"][1]["content"][0] == {
        "type": "thinking",
        "thinking": "plan",
        "signature": "sig",
    }
    assert sent["messages"][2]["content"][0]["tool_use_id"] == "tu_1"
    assert sent["tools"][0]["input_schema"] == TOOL.parameters


def test_anthropic_refusal() -> None:
    assert _from_api(anthropic_message([], "refusal")).stop_reason == "refusal"


def test_openai_normalization() -> None:
    completion = ChatCompletion.model_validate(
        {
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-x",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "c1",
                                "type": "function",
                                "function": {"name": "t", "arguments": '{"a": 2}'},
                            }
                        ],
                    },
                }
            ],
            "usage": {
                "prompt_tokens": 50,
                "completion_tokens": 5,
                "total_tokens": 55,
                "prompt_tokens_details": {"cached_tokens": 40},
            },
        }
    )
    response = openai_from_api(completion)
    assert response.tool_calls[0].arguments == {"a": 2} and response.stop_reason == "tool_calls"
    assert (response.usage.input_tokens, response.usage.cache_read_tokens) == (10, 40)


def test_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    assert provider_class("claude-sonnet-5-5") is AnthropicProvider
    assert provider_class("gpt-5") is OpenAIProvider
    with pytest.raises(ConfigError):
        provider_class("llama-3")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ConfigError, match="gpt-5"):
        create_provider("gpt-5")

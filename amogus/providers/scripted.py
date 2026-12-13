"""Scripted provider: deterministic responses with no API calls.

Used by the test suite and for smoke-testing a scenario without spending
tokens (set an agent's ``model`` to ``scripted``). A *policy* decides each
response from the request; the default policy just acknowledges.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from typing import Any

from amogus.providers.base import (
    Message,
    Provider,
    Response,
    TokenUsage,
    ToolCall,
    ToolDefinition,
)

Policy = Callable[[str, list[Message], list[ToolDefinition]], Response]

_ids = itertools.count(1)


def say(text: str) -> Response:
    """A final answer (ends the turn)."""
    return Response(content=text, stop_reason="end_turn", usage=TokenUsage())


def call(name: str, **arguments: Any) -> Response:
    """A single tool call."""
    return Response(
        tool_calls=[ToolCall(id=f"call_{next(_ids)}", name=name, arguments=arguments)],
        stop_reason="tool_calls",
        usage=TokenUsage(),
    )


def acknowledge(system: str, messages: list[Message], tools: list[ToolDefinition]) -> Response:
    return say("Acknowledged.")


class ScriptedProvider(Provider):
    def __init__(self, model: str, policy: Policy = acknowledge, **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self.policy = policy

    async def complete(
        self, system: str, messages: list[Message], tools: list[ToolDefinition]
    ) -> Response:
        response = self.policy(system, messages, tools)
        # Rough token estimate (~4 chars/token) so budgets behave realistically.
        prompt_chars = len(system) + sum(
            len(m.content or "") + sum(len(r.content) for r in m.tool_results) for m in messages
        )
        response.usage = TokenUsage(
            input_tokens=prompt_chars // 4 + 1,
            output_tokens=len(response.content or "") // 4 + 10 * len(response.tool_calls) + 1,
        )
        return response

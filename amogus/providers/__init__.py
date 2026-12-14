"""Provider registry: model-name prefix -> Provider class."""

from __future__ import annotations

from typing import Any

from amogus.exceptions import ConfigError
from amogus.providers.anthropic import AnthropicProvider
from amogus.providers.base import Provider
from amogus.providers.openai import OpenAIProvider
from amogus.providers.scripted import ScriptedProvider

_PROVIDERS: dict[str, type[Provider]] = {
    "claude": AnthropicProvider,
    "gpt": OpenAIProvider,
    "o1": OpenAIProvider,
    "o3": OpenAIProvider,
    "o4": OpenAIProvider,
    "scripted": ScriptedProvider,
}


def provider_class(model: str) -> type[Provider]:
    """The provider for ``model`` (longest matching prefix). Raises ConfigError."""
    matches = [p for p in _PROVIDERS if model.startswith(p)]
    if not matches:
        raise ConfigError(
            f"No provider for model {model!r}. Known prefixes: {', '.join(sorted(_PROVIDERS))}"
        )
    return _PROVIDERS[max(matches, key=len)]


def create_provider(model: str, **kwargs: Any) -> Provider:
    """Instantiate the provider for ``model``. Credential problems raise ConfigError."""
    cls = provider_class(model)
    try:
        return cls(model, **kwargs)
    except Exception as exc:  # e.g. OpenAI client with no OPENAI_API_KEY
        raise ConfigError(f"Cannot create provider for {model!r}: {exc}") from exc

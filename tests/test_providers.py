"""Tests for provider factory wiring."""

from __future__ import annotations

from unittest.mock import patch

from meg.config import MegConfig
from meg.providers import create_provider


def test_create_provider_passes_resolved_anthropic_model() -> None:
    config = MegConfig(
        anthropic_api_key="anthropic-key",
        openai_api_key=None,
        default_provider=None,
        anthropic_model="config-claude",
    )

    with patch("meg.providers.AnthropicProvider") as provider_cls:
        create_provider(config)

    provider_cls.assert_called_once_with(
        api_key="anthropic-key",
        model="config-claude",
    )


def test_create_provider_passes_cli_model_override() -> None:
    config = MegConfig(
        anthropic_api_key="anthropic-key",
        openai_api_key=None,
        default_provider=None,
        anthropic_model="config-claude",
    )

    with patch("meg.providers.AnthropicProvider") as provider_cls:
        create_provider(config, model_override="cli-claude")

    provider_cls.assert_called_once_with(
        api_key="anthropic-key",
        model="cli-claude",
    )


def test_create_provider_passes_resolved_openai_model() -> None:
    config = MegConfig(
        anthropic_api_key=None,
        openai_api_key="openai-key",
        default_provider=None,
        openai_model="config-gpt",
    )

    with patch("meg.providers.OpenAIProvider") as provider_cls:
        create_provider(config)

    provider_cls.assert_called_once_with(
        api_key="openai-key",
        model="config-gpt",
    )


class _FakeMessages:
    def __init__(self, response) -> None:
        self._response = response
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def _anthropic_with_reply(stop_reason: str, content: list):
    from types import SimpleNamespace

    from meg.providers.anthropic import AnthropicProvider

    provider = AnthropicProvider(api_key="test-key")
    messages = _FakeMessages(SimpleNamespace(stop_reason=stop_reason, content=content))
    provider._client = SimpleNamespace(messages=messages)
    return provider, messages


def test_anthropic_returns_text_and_skips_thinking_blocks() -> None:
    from types import SimpleNamespace

    provider, messages = _anthropic_with_reply(
        "end_turn",
        [
            SimpleNamespace(type="thinking", thinking="", signature="sig"),
            SimpleNamespace(type="text", text="COMMAND: ffmpeg -i a.mov b.mp4"),
        ],
    )

    assert provider.complete("system", "user") == "COMMAND: ffmpeg -i a.mov b.mp4"
    # Room for thinking as well as the reply.
    assert messages.calls[0]["max_tokens"] >= 16000


def test_anthropic_refusal_says_the_model_declined() -> None:
    import pytest

    provider, _ = _anthropic_with_reply("refusal", [])

    with pytest.raises(RuntimeError, match="declined this request"):
        provider.complete("system", "user")


def test_anthropic_cut_off_reply_is_reported() -> None:
    import pytest
    from types import SimpleNamespace

    provider, _ = _anthropic_with_reply(
        "max_tokens", [SimpleNamespace(type="text", text="COMMAND: ffmpeg -i")]
    )

    with pytest.raises(RuntimeError, match="cut off"):
        provider.complete("system", "user")

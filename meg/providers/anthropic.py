"""Anthropic (Claude) provider implementation."""

from __future__ import annotations

from anthropic import Anthropic

from meg.config import DEFAULT_ANTHROPIC_MODEL
from meg.providers.base import AIProvider

DEFAULT_TIMEOUT_S = 60.0
# Current Claude models think before answering, and that thinking counts
# toward this limit, so it is set well above the length of a reply.
MAX_TOKENS = 16000


class AnthropicProvider(AIProvider):
    """Claude backend via ``ANTHROPIC_API_KEY``."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_ANTHROPIC_MODEL,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        """Create a Claude provider client."""
        self._client = Anthropic(api_key=api_key, timeout=timeout_s)
        self._model = model

    def verify(self) -> None:
        """Listing models needs a valid key and costs nothing."""
        self._client.models.list(limit=1)

    def complete(self, system: str, user: str) -> str:
        """Run a Claude completion and return text content only."""
        response = self._client.messages.create(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("Claude declined this request. Rephrase it and try again.")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("Claude's reply was cut off before it finished. Try again.")
        # Read text blocks only: a reply can also hold thinking blocks.
        parts: list[str] = []
        for block in response.content:
            text = getattr(block, "text", None)
            if text:
                parts.append(text)
        return "\n".join(parts).strip()

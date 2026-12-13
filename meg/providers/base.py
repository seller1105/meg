"""Abstract interface for AI providers."""

from __future__ import annotations

from abc import ABC, abstractmethod


class AIProvider(ABC):
    """Contract for Claude and GPT backends."""

    @abstractmethod
    def complete(self, system: str, user: str) -> str:
        """Send a prompt and return the model response text."""
        ...

    def verify(self) -> None:
        """Check that the key is accepted, without asking the model anything.

        Raises the SDK's error when it is not. The default accepts any key.
        """
        return None


# What each provider says when the account has no credit left.
_ANTHROPIC_NO_CREDIT = ("credit balance is too low", "billing_error")
_OPENAI_NO_CREDIT = ("insufficient_quota", "exceeded your current quota")


def out_of_credit_message(exc: Exception) -> str | None:
    """One sentence for a request refused because the account is out of credit.

    Returns None for any other error. Anthropic answers 400 "Your credit balance
    is too low"; OpenAI answers 429 "insufficient_quota", which would otherwise
    read as a rate limit that waiting fixes.
    """
    lowered = str(exc).lower()
    if any(token in lowered for token in _OPENAI_NO_CREDIT):
        return "Your OpenAI account is out of credit. Add credit at platform.openai.com, then try again."
    if any(token in lowered for token in _ANTHROPIC_NO_CREDIT):
        return "Your Anthropic account is out of credit. Add credit at platform.claude.com, then try again."
    return None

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

"""Extension point for future game knowledge retrieval."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .models import GameState


class BaseKnowledgeRetriever(ABC):
    """Interface for optional game knowledge sources."""

    @abstractmethod
    def retrieve(self, game_state: GameState, query: str, top_k: int = 5) -> list[str]:
        """Return relevant knowledge snippets for a game state."""
        raise NotImplementedError


class EmptyKnowledgeRetriever(BaseKnowledgeRetriever):
    """First-version retriever that intentionally returns no external facts."""

    def retrieve(self, game_state: GameState, query: str, top_k: int = 5) -> list[str]:
        """Return an empty list until a knowledge source is configured."""
        return []

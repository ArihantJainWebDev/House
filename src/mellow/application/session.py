"""In-process conversation session state for the application layer."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from mellow.ports.chat_model import Message


@dataclass(slots=True)
class ConversationState:
    """Session turns kept in memory for one running Core process."""

    turns: deque[Message] = field(default_factory=deque)

    def append(self, message: Message) -> None:
        self.turns.append(message)

    def snapshot(self) -> tuple[Message, ...]:
        return tuple(self.turns)

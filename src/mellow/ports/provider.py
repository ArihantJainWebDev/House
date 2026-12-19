"""Provider boundary retained for M02 routing and quota injection."""

from __future__ import annotations

from typing import Protocol

from mellow.ports.chat_model import ChatModel


class Provider(ChatModel, Protocol):
    """One hosted or local model endpoint behind the existing ChatModel shape."""

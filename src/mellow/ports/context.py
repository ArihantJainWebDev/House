"""Context assembly boundary for profile and retrieved-memory injection."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from mellow.memory.types import MemoryHit, ProfileProjection
from mellow.ports.chat_model import Message, ModelRequest, ModelTask, ToolSpec


class ContextPort(Protocol):
    """Build model context from explicit profile, memory, and conversation inputs."""

    def assemble(
        self,
        *,
        profile: Iterable[ProfileProjection],
        memories: Iterable[MemoryHit],
        recent_turns: Iterable[Message],
        current_message: Message,
        tools: Iterable[ToolSpec] = (),
        task: ModelTask = ModelTask.CHAT,
    ) -> ModelRequest: ...


ContextAssemblerPort = ContextPort

__all__ = ["ContextAssemblerPort", "ContextPort"]

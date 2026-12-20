"""Context assembly boundary for profile and retrieved-memory injection."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from mellow.memory.types import MemoryHit, ProfileProjection
from mellow.profile.projector import SafeProfileSummary
from mellow.ports.chat_model import Message, ModelRequest, ModelTask, ToolSpec


class ContextPort(Protocol):
    """Build bounded model context from explicit M01 and M02 inputs."""

    def assemble(
        self,
        *,
        profile: Iterable[ProfileProjection | SafeProfileSummary] = (),
        memories: Iterable[MemoryHit] = (),
        recent_turns: Iterable[Message] = (),
        current_message: Message,
        tools: Iterable[ToolSpec] = (),
        task: ModelTask = ModelTask.CHAT,
    ) -> ModelRequest: ...


ContextAssemblerPort = ContextPort

__all__ = ["ContextAssemblerPort", "ContextPort"]

"""Scripted ``ChatModel`` for offline tests: replays fixed event sequences.

Deterministic and offline: no network, no clock reads, no randomness, no real
delays. Each instance owns its own queue of scripts and there is no
module-level mutable state.

How it behaves (the contract suite relies on this)
--------------------------------------------------
* A *script* is a tuple of ``ModelEvent`` replayed verbatim. Every call to
  ``stream()`` consumes the NEXT script, so a multi-round tool conversation
  is several scripts queued in order.
* A model may be configured with ``repeat_last=True`` for deterministic demo
  mode. After its queued scripts are consumed, it replays the last script for
  every subsequent call. The default remains one-shot so test setup mistakes
  still raise ``ScriptExhausted``.
* ``stream()`` consumes the script and records the request when it is
  *called*, not when iteration starts. Running out of scripts raises
  ``ScriptExhausted`` at that call unless repeat mode is enabled. That is a
  test-setup bug, not a provider failure, so it is an exception and not an
  ``ErrorEvent``.
* Events are yielded one at a time with ``await asyncio.sleep(0)`` before
  each, so cancellation points exist and consumers interleave.
* Nothing is added or enforced: a script is replayed exactly, including
  scripts that end without a terminal event (a truncated stream) or that
  carry events after a terminal one.
* Early close (``aclose()``) or task cancellation during iteration increments
  ``cancelled_streams``; ``asyncio.CancelledError`` is never swallowed. A
  stream closed before its first ``__anext__`` never started and is not
  counted. A stream that is fully consumed is counted in ``completed_streams``.
"""

from __future__ import annotations

import asyncio
import copy
from collections import deque
from collections.abc import AsyncIterator, Iterable

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode
from mellow.ports.chat_model import (
    Completed,
    ModelEvent,
    ModelRequest,
    ProviderName,
    TextDelta,
    ToolCallEvent,
    UsageReport,
)

type Script = tuple[ModelEvent, ...]


class ScriptExhausted(Exception):  # noqa: N818 - named for the condition, not "Error"
    """``stream()`` was called with no script left. A test-setup bug."""


def text_reply(
    *chunks: str,
    usage: UsageReport | None = None,
    finish_reason: str = "stop",
) -> Script:
    """Text chunks, then optional usage (before the terminal event), then ``Completed``."""
    events: list[ModelEvent] = [TextDelta(c) for c in chunks]
    if usage is not None:
        events.append(usage)
    events.append(Completed(finish_reason))
    return tuple(events)


def truncated_reply(*chunks: str) -> Script:
    """Text chunks and then the stream just ends: no ``Completed``, no ``ErrorEvent``."""
    return tuple(TextDelta(c) for c in chunks)


def tool_call_reply(
    call_id: str,
    name: str,
    arguments_json: str,
    usage: UsageReport | None = None,
) -> Script:
    """One tool call, optional usage, then ``Completed("tool_calls")``."""
    events: list[ModelEvent] = [ToolCallEvent(call_id, name, arguments_json)]
    if usage is not None:
        events.append(usage)
    events.append(Completed("tool_calls"))
    return tuple(events)


def error_script(code: ProviderErrorCode, provider: str, model: str) -> Script:
    """A single ``ErrorEvent``; ``retryable`` and the message come from the shared table."""
    return (ProviderError.of(code, provider, model).to_error_event(),)


def text_then_error(
    chunks: Iterable[str],
    code: ProviderErrorCode,
    provider: str,
    model: str,
) -> Script:
    """Text chunks, then a mid-stream ``ErrorEvent``."""
    return tuple(TextDelta(c) for c in chunks) + error_script(code, provider, model)


class ScriptedChatModel:
    """``ChatModel`` that replays queued scripts, one per ``stream()`` call."""

    def __init__(
        self,
        scripts: Iterable[Script] = (),
        *,
        provider: ProviderName = "local",
        model: str = "scripted",
        repeat_last: bool = False,
    ) -> None:
        self._provider: ProviderName = provider
        self._model = model
        self._scripts: deque[Script] = deque(tuple(s) for s in scripts)
        self._repeat_last = repeat_last
        self._last_script: Script | None = None
        self._requests: list[ModelRequest] = []
        self.cancelled_streams = 0
        self.completed_streams = 0

    @property
    def provider(self) -> ProviderName:
        return self._provider

    @property
    def model(self) -> str:
        return self._model

    def queue(self, script: Script) -> None:
        """Append a script for a later ``stream()`` call."""
        self._scripts.append(tuple(script))

    @property
    def requests(self) -> tuple[ModelRequest, ...]:
        """Snapshots of every request received, in call order."""
        return tuple(self._requests)

    @property
    def remaining_scripts(self) -> int:
        return len(self._scripts)

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        if self._scripts:
            script = self._scripts.popleft()
            self._last_script = script
        elif self._repeat_last and self._last_script is not None:
            script = self._last_script
        else:
            raise ScriptExhausted(
                f"no script left for call {len(self._requests) + 1} "
                f"on {self._provider}/{self._model}"
            )
        self._requests.append(copy.deepcopy(request))
        return self._replay(script)

    async def _replay(self, script: Script) -> AsyncIterator[ModelEvent]:
        try:
            for event in script:
                await asyncio.sleep(0)
                yield event
        except (GeneratorExit, asyncio.CancelledError):
            self.cancelled_streams += 1
            raise
        self.completed_streams += 1

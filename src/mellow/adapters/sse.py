"""Pure, I/O-free parsing for OpenAI-compatible server-sent-event chat streams.

Two small pieces, both synchronous and fully unit-testable without a socket:

* ``LineSplitter`` turns arbitrary byte chunks into complete text lines. A
  ``data:`` line may be split across chunks, and one chunk may carry many
  lines. Lines end at ``\\n``; a trailing ``\\r`` is removed (so ``\\r\\n``
  works). A bare ``\\r`` line ending is not supported (OpenAI-compatible
  servers do not send it).
* ``StreamTranslator`` turns lines into port ``ModelEvent`` values.

Completion rule
---------------
``Completed(finish_reason)`` is yielded only when BOTH a non-null
``finish_reason`` and the ``[DONE]`` sentinel have been seen. A stream that
ends without both yields neither ``Completed`` nor ``ErrorEvent``; the caller
marks the reply incomplete. ``finish_reason == "length"`` is reported as
``Completed("length")``: the adapter reports it, and the reasoning loop (not
this module) decides to treat it as an incomplete reply.

Safety
------
Malformed payloads become ``MalformedStreamError``. Its message is fixed text:
it never contains any part of the offending payload.
"""
from __future__ import annotations

import codecs
import json
from dataclasses import dataclass, field
from typing import Any

from mellow.ports.chat_model import (
    Completed,
    ModelEvent,
    TextDelta,
    ToolCallEvent,
    UsageReport,
)


class MalformedStreamError(Exception):
    """The stream broke the expected wire format. Carries no payload text."""

    def __init__(self) -> None:
        super().__init__("malformed model stream")


class LineSplitter:
    """Incrementally split byte chunks into text lines (UTF-8)."""

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self._pending = ""

    def feed(self, chunk: bytes) -> list[str]:
        """Add a chunk; return the complete lines it finished.

        Raises ``UnicodeDecodeError`` on invalid UTF-8.
        """
        self._pending += self._decoder.decode(chunk)
        *lines, self._pending = self._pending.split("\n")
        return [line.removesuffix("\r") for line in lines]

    def finish(self) -> list[str]:
        """Flush at end of stream: any unterminated final line."""
        self._pending += self._decoder.decode(b"", final=True)
        rest, self._pending = self._pending, ""
        return [rest.removesuffix("\r")] if rest else []


@dataclass(slots=True)
class _ToolSlot:
    call_id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)


class StreamTranslator:
    """Stateful line to event translator for one response stream."""

    def __init__(self) -> None:
        self._slots: dict[int, _ToolSlot] = {}
        self._last_index = 0
        self._finish_reason: str | None = None
        self._usage: UsageReport | None = None
        self.finished = False
        """True once ``[DONE]`` was seen; the caller should stop reading."""

    def feed_line(self, line: str) -> list[ModelEvent]:
        """Translate one line. Raises ``MalformedStreamError`` on bad payloads."""
        if not line.startswith("data:"):
            return []  # blank, ``:`` comment/keepalive, ``event:``, ``id:``, ``retry:``
        payload = line[5:].strip()
        if payload == "[DONE]":
            self.finished = True
            return self._close()
        if not payload:
            return []
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            raise MalformedStreamError from None
        return self._on_chunk(chunk)

    def end_of_stream(self) -> list[ModelEvent]:
        """Clean EOF without ``[DONE]``: flush usage only, never ``Completed``."""
        usage, self._usage = self._usage, None
        return [usage] if usage is not None else []

    # -- internals ---------------------------------------------------------

    def _close(self) -> list[ModelEvent]:
        events = self.end_of_stream()
        if self._finish_reason is not None:
            events.append(Completed(self._finish_reason))
        return events

    def _on_chunk(self, chunk: object) -> list[ModelEvent]:
        if not isinstance(chunk, dict):
            raise MalformedStreamError
        if "error" in chunk:
            # Mid-stream error object (for example OpenRouter). Content is never read.
            raise MalformedStreamError
        events: list[ModelEvent] = []
        choices = chunk.get("choices")
        if choices is not None and not isinstance(choices, list):
            raise MalformedStreamError
        if choices:
            events.extend(self._on_choice(choices[0]))
        usage = chunk.get("usage")
        if usage is not None:
            self._usage = _parse_usage(usage)
        return events

    def _on_choice(self, choice: object) -> list[ModelEvent]:
        if not isinstance(choice, dict):
            raise MalformedStreamError
        events: list[ModelEvent] = []
        delta = choice.get("delta")
        if delta is not None:
            if not isinstance(delta, dict):
                raise MalformedStreamError
            content = delta.get("content")
            if content is not None:
                if not isinstance(content, str):
                    raise MalformedStreamError
                if content:
                    events.append(TextDelta(content))
            fragments = delta.get("tool_calls")
            if fragments is not None:
                if not isinstance(fragments, list):
                    raise MalformedStreamError
                for fragment in fragments:
                    self._on_fragment(fragment)
        reason = choice.get("finish_reason")
        if reason is not None:
            if not isinstance(reason, str) or not reason:
                raise MalformedStreamError
            self._finish_reason = reason
            events.extend(self._take_tool_calls())
        return events

    def _on_fragment(self, fragment: object) -> None:
        if not isinstance(fragment, dict):
            raise MalformedStreamError
        call_id = fragment.get("id")
        index = fragment.get("index")
        if not isinstance(index, int) or isinstance(index, bool):
            # No index: a fragment with an id starts a new call, otherwise it
            # continues the most recent one.
            index = self._last_index + 1 if (call_id and self._slots) else self._last_index
        self._last_index = index
        slot = self._slots.setdefault(index, _ToolSlot())
        if call_id is not None:
            if not isinstance(call_id, str):
                raise MalformedStreamError
            if call_id and not slot.call_id:
                slot.call_id = call_id
        function: Any = fragment.get("function")
        if function is None:
            return
        if not isinstance(function, dict):
            raise MalformedStreamError
        name = function.get("name")
        if name is not None:
            if not isinstance(name, str):
                raise MalformedStreamError
            if name and not slot.name:
                slot.name = name
        arguments = function.get("arguments")
        if arguments is not None:
            if not isinstance(arguments, str):
                raise MalformedStreamError
            slot.arguments.append(arguments)

    def _take_tool_calls(self) -> list[ModelEvent]:
        events: list[ModelEvent] = []
        for index in sorted(self._slots):
            slot = self._slots[index]
            if not slot.name:
                raise MalformedStreamError
            events.append(
                ToolCallEvent(
                    call_id=slot.call_id or f"call_{index}",
                    name=slot.name,
                    arguments="".join(slot.arguments),
                )
            )
        self._slots.clear()
        return events


def _count(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise MalformedStreamError
    return value


def _parse_usage(usage: object) -> UsageReport:
    if not isinstance(usage, dict):
        raise MalformedStreamError
    return UsageReport(
        prompt_tokens=_count(usage.get("prompt_tokens")),
        completion_tokens=_count(usage.get("completion_tokens")),
        total_tokens=_count(usage.get("total_tokens")),
    )

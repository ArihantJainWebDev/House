"""``ChatModel`` port: the one contract for streaming and non-streaming model calls.

Types only, no I/O. Adapters (hosted OpenAI-compatible endpoints, a local
endpoint, scripted fakes) implement ``ChatModel``; the Provider Layer and the
Reasoning Loop depend only on this module and ``mellow.shared``.

Stream contract
---------------
* Events are yielded in the order the provider produced them.
* A normal stream ends with exactly one ``Completed``. A stream that ends
  without ``Completed`` and without ``ErrorEvent`` was truncated and callers
  must mark the reply incomplete.
* An errored stream ends with one ``ErrorEvent``. Nothing follows a terminal
  event (see ``is_terminal``).
* Adapters never raise for provider failures (timeout, 429, 5xx, bad auth,
  malformed stream, connection loss). They yield an ``ErrorEvent``. Only
  programmer errors may raise.
* Cancellation is by closing the iterator (``aclose()``) or cancelling the
  consuming task. The adapter must then release its connection and resources.
* ``ErrorEvent`` text is safe by construction: never a raw body, header, URL
  with credentials or key.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, Protocol

type ProviderName = Literal["groq", "openrouter", "nvidia", "local"]
"""Closed set of provider names.

``bootstrap.settings.PROVIDERS`` currently holds the same four names as a
``frozenset[str]``. Settings can later adopt this type with
``PROVIDERS = frozenset(typing.get_args(ProviderName.__value__))`` and narrow
``ModelRef.provider`` to ``ProviderName`` (``bootstrap`` may import ``ports``).
Not done in this task; settings.py is unchanged.
"""

type MessageRole = Literal["system", "user", "assistant", "tool"]


class ModelTask(StrEnum):
    """What a model call is for. Each task maps to its own provider chain."""

    CHAT = "chat"
    EVALUATION = "evaluation"


@dataclass(frozen=True, slots=True)
class ModelRef:
    """One entry of a provider chain: a provider name and a model id.

    This is the canonical chain entry type for ``domain``, which cannot import
    ``bootstrap``. ``bootstrap/settings.py`` has a structurally identical
    ``ModelRef`` (with ``provider`` typed as ``str``); the two will be aligned
    when wiring is built.
    """

    provider: ProviderName
    model: str


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool call made by the assistant, carried on an assistant ``Message``.

    ``arguments`` is the raw JSON string exactly as the model produced it.
    """

    call_id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class Message:
    """One conversation message.

    * ``assistant`` messages that called tools carry them in ``tool_calls``.
    * ``tool`` messages carry the result in ``content`` and set
      ``tool_call_id`` to the call they answer; ``name`` is the tool name.
    """

    role: MessageRole
    content: str
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A tool offered to the model. ``parameters`` is a JSON-schema object.

    The dataclass is frozen but ``parameters`` is a mapping; treat it as
    read-only.
    """

    name: str
    description: str
    parameters: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CallOptions:
    """Per-call tuning. ``None`` means "use the provider default"."""

    temperature: float | None = None
    max_tokens: int | None = None
    timeout_seconds: float | None = 60.0


@dataclass(frozen=True, slots=True)
class ModelRequest:
    """Everything an adapter needs for one call."""

    task: ModelTask
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...] = ()
    options: CallOptions = field(default_factory=CallOptions)


@dataclass(frozen=True, slots=True)
class TextDelta:
    """An incremental piece of reply text."""

    text: str


@dataclass(frozen=True, slots=True)
class ToolCallEvent:
    """A complete tool call. Adapters assemble streamed argument fragments and
    yield one event per call once its arguments are whole.

    ``arguments`` is the raw JSON string; it is not validated here
    (validation belongs to the Tool Registry).
    """

    call_id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class UsageReport:
    """Token usage as reported by the provider. ``None`` means not reported."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class Completed:
    """Explicit normal-completion signal, e.g. ``"stop"`` or ``"tool_calls"``.

    Its absence at stream end means the stream was truncated.
    """

    finish_reason: str


@dataclass(frozen=True, slots=True)
class ErrorEvent:
    """A provider failure as a value. Text is safe by construction.

    Carries no raw body, header, key or exception object. ``retryable`` tells
    the Provider Layer whether to fall back to the next provider.
    """

    code: str
    safe_message: str
    retryable: bool


type ModelEvent = TextDelta | ToolCallEvent | UsageReport | Completed | ErrorEvent
"""Closed set of stream events, discriminated by class (use ``match``/``isinstance``)."""


def is_terminal(event: ModelEvent) -> bool:
    """True for the events that end a stream: ``Completed`` and ``ErrorEvent``."""
    return isinstance(event, Completed | ErrorEvent)


class ChatModel(Protocol):
    """Port for one configured provider/model pair.

    ``stream`` is declared as a plain ``def`` returning ``AsyncIterator`` so
    that an ``async def`` generator (``yield`` inside) satisfies it under
    type checkers; a declared ``async def`` would instead mean a coroutine
    that returns an iterator. Callers use ``async for event in model.stream(r)``.
    Evaluation (non-streaming) calls use the same method and collect events.

    ``provider`` and ``model`` identify the pair for trace events.
    """

    @property
    def provider(self) -> ProviderName: ...

    @property
    def model(self) -> str: ...

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]: ...

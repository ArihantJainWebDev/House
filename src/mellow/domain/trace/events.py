"""Versioned trace events: the shape of one step of one request.

Privacy rule (decision 0007)
----------------------------
The trace records the SHAPE of a request, not its words: lengths, counts,
names, codes, durations. No event kind has a free-text field, so conversation
text cannot ride along. Every string field is either identifier-like with a
length cap, code-like with a length cap, or a member of a closed set. The one
JSON-object field is ``tool.invoked.arguments`` (requirement 8.7 asks for the
validated arguments); it is size- and depth-bounded and the redaction guard
(task 3.2) runs over it before persistence or publication.

Construction
------------
Build events with ``make_event`` (or ``event_from_json_dict``), which return a
``Result``. ``TraceEvent`` is a plain frozen dataclass; constructing it
directly skips validation and is not supported outside this module.

An event is immutable: ``data`` is a read-only mapping over a private copy, with
nested lists frozen to tuples and nested objects to read-only mappings.
Serialisation thaws them back to ``list`` and ``dict``.

Sequence numbers are allocated by the emitter (task 3.4). Here only
``seq >= 1`` is checked.

Errors are safe by construction: messages name the event kind and a schema
field, never a supplied value, and never an unknown field's name.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType

from mellow.domain.providers.layer import CallOutcome, ModelCallRecord
from mellow.ports.chat_model import ModelTask
from mellow.shared.errors import ValidationError
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result, utc_timestamp

TRACE_SCHEMA_VERSION = 1
"""Serialised schema version. Part of the JSON form; an unknown version is rejected."""

MAX_EVENT_DATA_BYTES = 8 * 1024
"""Cap on the compact JSON size of an event's ``data``."""

MAX_ARGUMENTS_BYTES = 2 * 1024
"""Cap on the compact JSON size of ``tool.invoked.arguments``."""

MAX_JSON_DEPTH = 6
MAX_LIST_ITEMS = 256
MAX_IDENT_LENGTH = 200
MAX_CODE_LENGTH = 64
MAX_NAME_LENGTH = 64
_MAX_COUNT = 10**12
_MAX_JSON_INT = 2**63
INVALID_CODE = "trace_event_invalid"

type JsonValue = None | bool | int | float | str | Sequence[JsonValue] | Mapping[str, JsonValue]
"""A JSON value. Inside a ``TraceEvent`` lists are tuples and objects are read-only mappings."""


class EventKind(StrEnum):
    """Closed set of trace event kinds (the wire values)."""

    INPUT_RECEIVED = "input.received"
    CONTEXT_ASSEMBLED = "context.assembled"
    MODEL_CALL = "model.call"
    TOOL_INVOKED = "tool.invoked"
    TOOL_RESULT = "tool.result"
    REPLY_DELTA = "reply.delta"
    REPLY_COMPLETED = "reply.completed"
    REPLY_INCOMPLETE = "reply.incomplete"
    MEMORY_SENSITIVITY = "memory.sensitivity_decision"
    HEALTH_CHANGED = "health.changed"


class FieldType(StrEnum):
    """Allowed field types. There is deliberately no unconstrained-text type."""

    INT = "int"
    NUMBER = "number"
    BOOL = "bool"
    IDENT = "ident"  # identifier-like string, length-capped
    CODE = "code"  # short lowercase code, length-capped
    ENUM = "enum"  # member of a closed set
    IDENT_LIST = "ident_list"  # list of identifier-like strings
    JSON_OBJECT = "json_object"  # bounded JSON object (tool arguments only)


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One field of an event kind's data.

    New observability fields may be optional so older persisted trace events
    remain readable while current emitters add safe diagnostics.
    """

    name: str
    type: FieldType
    nullable: bool = False
    required: bool = True
    minimum: float = 0
    maximum: float = _MAX_COUNT
    max_length: int = MAX_IDENT_LENGTH
    choices: tuple[str, ...] = ()


_IDENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]*")
_CODE_RE = re.compile(r"[a-z0-9][a-z0-9_.\-]*")
_TIME_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})\.(\d{6})Z")

_CHANNELS = ("chat", "api", "eval")
_TOOL_STATUSES = ("ok", "error", "unavailable", "invalid_arguments")
_REPLY_REASONS = ("truncated", "cancelled", "error", "sensitivity")
_HEALTH_KINDS = ("provider", "tool")
_HEALTH_STATES = ("available", "unavailable", "unknown")
_TASKS = tuple(t.value for t in ModelTask)
_OUTCOMES = tuple(o.value for o in CallOutcome)


def _f(name: str, type_: FieldType, **kw: object) -> FieldSpec:
    return FieldSpec(name, type_, **kw)  # type: ignore[arg-type]


_I, _N, _B = FieldType.INT, FieldType.NUMBER, FieldType.BOOL
_ID, _CD, _EN = FieldType.IDENT, FieldType.CODE, FieldType.ENUM

EVENT_SCHEMAS: Mapping[EventKind, tuple[FieldSpec, ...]] = MappingProxyType(
    {
        EventKind.INPUT_RECEIVED: (
            _f("chars", _I),
            _f("channel", _EN, choices=_CHANNELS),
        ),
        EventKind.CONTEXT_ASSEMBLED: (
            _f("messages", _I),
            _f("tools_offered", FieldType.IDENT_LIST, max_length=MAX_NAME_LENGTH),
            _f("approx_tokens", _I),
            _f("budget_tokens", _I),
            _f("manifest_included", _B),
            # Optional for backwards-compatible replay of older trace rows.
            _f("omitted_turns", _I, required=False),
            _f("omitted_memories", _I, required=False),
            _f("reduced_context", _B, required=False),
        ),
        EventKind.MODEL_CALL: (
            _f("task", _EN, choices=_TASKS),
            _f("provider", _ID, max_length=MAX_NAME_LENGTH),
            _f("model", _ID),
            _f("fallback", _B),
            _f("outcome", _EN, choices=_OUTCOMES),
            _f("error_code", _CD, nullable=True, max_length=MAX_CODE_LENGTH),
            _f("retryable", _B, nullable=True),
            _f("latency_ms", _N),
            _f("first_event_ms", _N, nullable=True),
            _f("prompt_tokens", _I, nullable=True),
            _f("completion_tokens", _I, nullable=True),
            _f("total_tokens", _I, nullable=True),
            _f("finish_reason", _ID, nullable=True, max_length=MAX_NAME_LENGTH),
        ),
        EventKind.TOOL_INVOKED: (
            _f("tool", _ID, max_length=MAX_NAME_LENGTH),
            _f("arguments", FieldType.JSON_OBJECT),
            _f("call_id", _ID),
        ),
        EventKind.TOOL_RESULT: (
            _f("tool", _ID, max_length=MAX_NAME_LENGTH),
            _f("call_id", _ID),
            _f("status", _EN, choices=_TOOL_STATUSES),
            _f("duration_ms", _N),
            _f("error_code", _CD, nullable=True, max_length=MAX_CODE_LENGTH),
        ),
        EventKind.REPLY_DELTA: (_f("chars", _I, minimum=1),),
        EventKind.REPLY_COMPLETED: (
            _f("finish_reason", _ID, max_length=MAX_NAME_LENGTH),
            _f("chars", _I),
            _f("chunks", _I),
        ),
        EventKind.REPLY_INCOMPLETE: (
            _f("reason", _EN, choices=_REPLY_REASONS),
            _f("chars", _I),
            _f("chunks", _I),
            _f("error_code", _CD, nullable=True, max_length=MAX_CODE_LENGTH),
        ),
        EventKind.MEMORY_SENSITIVITY: (
            # Only the decision shape: category, route, redaction state.  The
            # classified value itself can never ride along (requirement 5.4).
            _f("category", _CD, max_length=MAX_CODE_LENGTH),
            _f("route", _EN, choices=("local", "hosted")),
            _f("redacted", _B),
        ),
        EventKind.HEALTH_CHANGED: (
            _f("component", _ID, max_length=MAX_NAME_LENGTH),
            _f("kind", _EN, choices=_HEALTH_KINDS),
            _f("from_status", _EN, choices=_HEALTH_STATES),
            _f("to_status", _EN, choices=_HEALTH_STATES),
            _f("reason", _CD, max_length=MAX_CODE_LENGTH),
        ),
    }
)
"""Per-kind data schema table: the only place that says which fields an event may carry."""


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One step of one request. Build with ``make_event``; see the module docstring."""

    trace_id: TraceId
    seq: int
    at: datetime
    kind: EventKind
    data: Mapping[str, JsonValue]


def _invalid(message: str) -> Err[ValidationError]:
    return Err(ValidationError(message, code=INVALID_CODE))


# --- JSON helpers -----------------------------------------------------------


def _json_problem(value: object, depth: int = 0) -> str | None:
    """Return why ``value`` is not an acceptable JSON value, or ``None``. Never echoes it."""
    if depth > MAX_JSON_DEPTH:
        return "nested too deeply"
    if value is None or isinstance(value, bool | str):
        return None
    if isinstance(value, int):
        return None if abs(value) <= _MAX_JSON_INT else "integer out of range"
    if isinstance(value, float):
        return None if math.isfinite(value) else "number is not finite"
    if isinstance(value, list | tuple):
        if len(value) > MAX_LIST_ITEMS:
            return "list too long"
        for item in value:
            problem = _json_problem(item, depth + 1)
            if problem:
                return problem
        return None
    if isinstance(value, Mapping):
        if len(value) > MAX_LIST_ITEMS:
            return "object too large"
        for key, item in value.items():
            if not isinstance(key, str):
                return "object key is not a string"
            problem = _json_problem(item, depth + 1)
            if problem:
                return problem
        return None
    return "value is not JSON"


def _freeze(value: object) -> JsonValue:
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _freeze(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_freeze(v) for v in value)
    return value  # type: ignore[return-value]


def _thaw(value: object) -> JsonValue:
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_thaw(v) for v in value]
    return value  # type: ignore[return-value]


def _json_size(value: object) -> int | None:
    """Compact JSON size in bytes, or ``None`` if the value cannot be serialised."""
    try:
        return len(json.dumps(_thaw(value), separators=(",", ":"), allow_nan=False).encode("ascii"))
    except (ValueError, TypeError):
        return None


# --- per-field validation ---------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_str(value: object, pattern: re.Pattern[str], max_length: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= max_length
        and pattern.fullmatch(value) is not None
    )


def _field_problem(spec: FieldSpec, value: object) -> str | None:
    """Return a short reason the value is invalid for ``spec``, or ``None``."""
    t = spec.type
    if t is FieldType.BOOL:
        return None if isinstance(value, bool) else "must be a boolean"
    if t is FieldType.INT:
        if not _is_int(value):
            return "must be an integer"
        assert isinstance(value, int)  # noqa: S101 - narrowing for the type checker
        return None if spec.minimum <= value <= spec.maximum else "out of range"
    if t is FieldType.NUMBER:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return "must be a number"
        if isinstance(value, float) and not math.isfinite(value):
            return "must be finite"
        return None if spec.minimum <= value <= spec.maximum else "out of range"
    if t is FieldType.IDENT:
        return None if _check_str(value, _IDENT_RE, spec.max_length) else "must be a short identifier"
    if t is FieldType.CODE:
        return None if _check_str(value, _CODE_RE, spec.max_length) else "must be a short code"
    if t is FieldType.ENUM:
        return None if isinstance(value, str) and value in spec.choices else "not an allowed value"
    if t is FieldType.IDENT_LIST:
        if not isinstance(value, list | tuple) or len(value) > MAX_LIST_ITEMS:
            return "must be a short list"
        if not all(_check_str(v, _IDENT_RE, spec.max_length) for v in value):
            return "items must be short identifiers"
        return None
    # JSON_OBJECT
    if not isinstance(value, Mapping):
        return "must be an object"
    problem = _json_problem(value)
    if problem:
        return problem
    size = _json_size(value)
    if size is None or size > MAX_ARGUMENTS_BYTES:
        return "too large"
    return None


def validate_event_data(
    kind: EventKind, data: Mapping[str, object]
) -> Result[Mapping[str, JsonValue], ValidationError]:
    """Validate ``data`` against the schema for ``kind``; return an immutable copy."""
    if not isinstance(data, Mapping):
        return _invalid(f"{kind.value}: data must be an object")
    specs = EVENT_SCHEMAS[kind]
    known = {s.name for s in specs}
    if any(not isinstance(k, str) or k not in known for k in data):
        return _invalid(f"{kind.value}: data has an unknown field")
    out: dict[str, JsonValue] = {}
    for spec in specs:
        if spec.name not in data:
            if not spec.required:
                continue
            return _invalid(f"{kind.value}: missing required field {spec.name!r}")
        value = data[spec.name]
        if value is None:
            if not spec.nullable:
                return _invalid(f"{kind.value}: field {spec.name!r} must not be null")
            out[spec.name] = None
            continue
        problem = _field_problem(spec, value)
        if problem:
            return _invalid(f"{kind.value}: field {spec.name!r} {problem}")
        out[spec.name] = _freeze(value)
    size = _json_size(out)
    if size is None or size > MAX_EVENT_DATA_BYTES:
        return _invalid(f"{kind.value}: event data is too large")
    return Ok(MappingProxyType(out))


# --- construction -----------------------------------------------------------


def make_event(
    trace_id: str,
    seq: int,
    at: datetime,
    kind: EventKind | str,
    data: Mapping[str, object],
) -> Result[TraceEvent, ValidationError]:
    """Validate and build a ``TraceEvent``. Expected failures are returned, not raised."""
    if not _check_str(trace_id, _IDENT_RE, MAX_IDENT_LENGTH):
        return _invalid("trace id must be a short identifier")
    if not _is_int(seq) or seq < 1:
        return _invalid("seq must be an integer >= 1")
    if not isinstance(at, datetime):
        return _invalid("timestamp must be a datetime")
    stamp = utc_timestamp(at)
    if isinstance(stamp, Err):
        return _invalid("timestamp must be timezone-aware")
    try:
        event_kind = EventKind(kind)
    except ValueError:
        return _invalid("unknown event kind")
    checked = validate_event_data(event_kind, data)
    if isinstance(checked, Err):
        return checked
    return Ok(
        TraceEvent(
            trace_id=TraceId(trace_id),
            seq=seq,
            at=stamp.value,
            kind=event_kind,
            data=checked.value,
        )
    )


# --- model.call helper ------------------------------------------------------


def model_call_data(record: ModelCallRecord) -> dict[str, JsonValue]:
    """Build ``model.call`` data from a ``ModelCallRecord``. Pure.

    ``finish_reason`` comes from the provider; if it is not identifier-like it is
    replaced by ``"unrecognised"`` so an odd provider value cannot drop the event.
    """
    finish = record.finish_reason
    if finish is not None and not _check_str(finish, _IDENT_RE, MAX_NAME_LENGTH):
        finish = "unrecognised"
    return {
        "task": record.task.value,
        "provider": record.provider,
        "model": record.model,
        "fallback": record.fallback,
        "outcome": record.outcome.value,
        "error_code": record.error_code,
        "retryable": record.retryable,
        "latency_ms": record.latency_ms,
        "first_event_ms": record.first_event_ms,
        "prompt_tokens": record.prompt_tokens,
        "completion_tokens": record.completion_tokens,
        "total_tokens": record.total_tokens,
        "finish_reason": finish,
    }


# --- serialisation ----------------------------------------------------------

_JSON_KEYS = frozenset({"schema_version", "trace_id", "seq", "at", "kind", "data"})


def format_timestamp(at: datetime) -> str:
    """ISO-8601 UTC with microseconds and a trailing ``Z``. ``at`` must be aware."""
    u = at.astimezone(UTC)
    return (
        f"{u.year:04d}-{u.month:02d}-{u.day:02d}T"
        f"{u.hour:02d}:{u.minute:02d}:{u.second:02d}.{u.microsecond:06d}Z"
    )


def parse_timestamp(text: object) -> datetime | None:
    """Inverse of ``format_timestamp``; ``None`` if ``text`` is not exactly that form."""
    if not isinstance(text, str):
        return None
    m = _TIME_RE.fullmatch(text)
    if m is None:
        return None
    try:
        y, mo, d, h, mi, s, us = (int(g) for g in m.groups())
        return datetime(y, mo, d, h, mi, s, us, tzinfo=UTC)
    except ValueError:
        return None


def event_to_json_dict(event: TraceEvent) -> dict[str, JsonValue]:
    """JSON-compatible form of ``event``, including the schema version."""
    return {
        "schema_version": TRACE_SCHEMA_VERSION,
        "trace_id": str(event.trace_id),
        "seq": event.seq,
        "at": format_timestamp(event.at),
        "kind": event.kind.value,
        "data": _thaw(event.data),  # type: ignore[dict-item]
    }


def event_from_json_dict(raw: Mapping[str, object]) -> Result[TraceEvent, ValidationError]:
    """Parse and validate the form produced by ``event_to_json_dict``."""
    if not isinstance(raw, Mapping) or set(raw) != _JSON_KEYS:
        return _invalid("trace event record has the wrong fields")
    version = raw["schema_version"]
    if not _is_int(version) or version != TRACE_SCHEMA_VERSION:
        return _invalid("unsupported trace schema version")
    at = parse_timestamp(raw["at"])
    if at is None:
        return _invalid("timestamp is not an ISO-8601 UTC string")
    trace_id, seq, kind, data = raw["trace_id"], raw["seq"], raw["kind"], raw["data"]
    if not isinstance(trace_id, str) or not isinstance(kind, str):
        return _invalid("trace id and kind must be strings")
    if not isinstance(data, Mapping):
        return _invalid("data must be an object")
    return make_event(trace_id, seq, at, kind, data)  # type: ignore[arg-type]

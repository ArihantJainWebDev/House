"""Unit tests for trace events: per-kind validation, immutability, serialisation, privacy."""

from __future__ import annotations

import copy
import dataclasses
import json
import math
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, timezone

import pytest

from mellow.domain.providers.layer import CallOutcome, ModelCallRecord
from mellow.domain.trace.events import (
    EVENT_SCHEMAS,
    MAX_EVENT_DATA_BYTES,
    TRACE_SCHEMA_VERSION,
    EventKind,
    FieldSpec,
    FieldType,
    TraceEvent,
    event_from_json_dict,
    event_to_json_dict,
    make_event,
    model_call_data,
    validate_event_data,
)
from mellow.ports.chat_model import ModelTask
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok

AT = datetime(2025, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)

VALID: dict[EventKind, dict[str, object]] = {
    EventKind.INPUT_RECEIVED: {"chars": 12, "channel": "chat"},
    EventKind.CONTEXT_ASSEMBLED: {
        "messages": 3,
        "tools_offered": ["capability_status", "screen"],
        "approx_tokens": 420,
        "budget_tokens": 8000,
        "manifest_included": True,
    },
    EventKind.MODEL_CALL: {
        "task": "chat",
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "fallback": False,
        "outcome": "completed",
        "error_code": None,
        "retryable": None,
        "latency_ms": 123.5,
        "first_event_ms": 40,
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "finish_reason": "stop",
    },
    EventKind.TOOL_INVOKED: {
        "tool": "capability_status",
        "arguments": {"detail": True, "names": ["a", "b"], "nested": {"n": 1.5, "z": None}},
        "call_id": "call_abc123",
    },
    EventKind.TOOL_RESULT: {
        "tool": "capability_status",
        "call_id": "call_abc123",
        "status": "ok",
        "duration_ms": 3,
        "error_code": None,
    },
    EventKind.REPLY_DELTA: {"chars": 4},
    EventKind.REPLY_COMPLETED: {"finish_reason": "stop", "chars": 90, "chunks": 7},
    EventKind.REPLY_INCOMPLETE: {
        "reason": "error",
        "chars": 10,
        "chunks": 2,
        "error_code": "timeout",
    },
    EventKind.MEMORY_SENSITIVITY: {
        "category": "credentials",
        "route": "local",
        "redacted": True,
    },
    EventKind.HEALTH_CHANGED: {
        "component": "groq",
        "kind": "provider",
        "from_status": "available",
        "to_status": "unavailable",
        "reason": "rate_limited",
    },
}

ALL_KINDS = list(EventKind)


def build(kind: EventKind, data: Mapping[str, object] | None = None, **kw: object):
    args = {"trace_id": "t1", "seq": 1, "at": AT}
    args.update(kw)
    return make_event(args["trace_id"], args["seq"], args["at"], kind, VALID[kind] if data is None else data)  # type: ignore[arg-type]


def bad_values(spec: FieldSpec) -> list[object]:
    """Values that must be rejected for ``spec`` (type confusion, bounds, closed sets)."""
    t = spec.type
    if t is FieldType.BOOL:
        return [1, "true", []]
    if t is FieldType.INT:
        return [True, "1", 1.5, -1, math.nan, [1]] + ([0] if spec.minimum > 0 else [])
    if t is FieldType.NUMBER:
        return [True, "1", -0.5, math.nan, math.inf, -math.inf, [1]]
    if t is FieldType.IDENT:
        return [123, "", "x" * (spec.max_length + 1), "has space", "new\nline", ["a"]]
    if t is FieldType.CODE:
        return [123, "", "UPPER", "x" * (spec.max_length + 1), "has space"]
    if t is FieldType.ENUM:
        return ["bogus", 1, "", []]
    if t is FieldType.IDENT_LIST:
        return ["abc", [1], ["a b"], ["x" * (spec.max_length + 1)], [""], 5]
    return [[], "x", {"a": {1, 2}}, {"a": b"x"}, {"a": object()}, {"a": math.nan}, {"a": math.inf}, {1: 2}]


# --- valid examples ---------------------------------------------------------


def test_event_kinds_are_exactly_the_specified_set() -> None:
    assert [k.value for k in EventKind] == [
        "input.received",
        "context.assembled",
        "model.call",
        "tool.invoked",
        "tool.result",
        "reply.delta",
        "reply.completed",
        "reply.incomplete",
        "memory.sensitivity_decision",
        "health.changed",
    ]
    assert set(EVENT_SCHEMAS) == set(EventKind) == set(VALID)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_valid_example_is_accepted(kind: EventKind) -> None:
    result = build(kind)
    assert isinstance(result, Ok)
    event = result.value
    assert event.kind is kind
    assert event.seq == 1
    assert set(event.data) == set(VALID[kind])


# --- rejections, per kind ---------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_missing_required_field_is_rejected(kind: EventKind) -> None:
    for spec in EVENT_SCHEMAS[kind]:
        if not spec.required:
            continue
        data = {k: v for k, v in VALID[kind].items() if k != spec.name}
        assert isinstance(build(kind, data), Err), spec.name


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_unknown_field_is_rejected(kind: EventKind) -> None:
    assert isinstance(build(kind, {**VALID[kind], "extra": 1}), Err)
    assert isinstance(build(kind, {**VALID[kind], "text": "hello"}), Err)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_bad_values_are_rejected_for_every_field(kind: EventKind) -> None:
    for spec in EVENT_SCHEMAS[kind]:
        for bad in bad_values(spec):
            result = build(kind, {**VALID[kind], spec.name: bad})
            assert isinstance(result, Err), (kind, spec.name, bad)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_null_only_allowed_where_declared(kind: EventKind) -> None:
    for spec in EVENT_SCHEMAS[kind]:
        result = build(kind, {**VALID[kind], spec.name: None})
        assert isinstance(result, Ok) == spec.nullable, spec.name


def test_bool_is_not_an_integer_count() -> None:
    assert isinstance(build(EventKind.REPLY_DELTA, {"chars": True}), Err)
    assert isinstance(build(EventKind.INPUT_RECEIVED, {"chars": False, "channel": "chat"}), Err)
    assert isinstance(
        build(EventKind.MODEL_CALL, {**VALID[EventKind.MODEL_CALL], "total_tokens": True}), Err
    )


def test_numbers_must_be_non_negative_and_finite() -> None:
    base = VALID[EventKind.TOOL_RESULT]
    assert isinstance(build(EventKind.TOOL_RESULT, {**base, "duration_ms": 0}), Ok)
    for bad in (-1, -0.001, math.nan, math.inf):
        assert isinstance(build(EventKind.TOOL_RESULT, {**base, "duration_ms": bad}), Err)


def test_reply_delta_needs_at_least_one_char() -> None:
    assert isinstance(build(EventKind.REPLY_DELTA, {"chars": 0}), Err)
    assert isinstance(build(EventKind.REPLY_DELTA, {"chars": 1}), Ok)


def test_identifier_length_cap() -> None:
    base = VALID[EventKind.TOOL_RESULT]
    assert isinstance(build(EventKind.TOOL_RESULT, {**base, "call_id": "a" * 200}), Ok)
    assert isinstance(build(EventKind.TOOL_RESULT, {**base, "call_id": "a" * 201}), Err)
    assert isinstance(build(EventKind.TOOL_RESULT, {**base, "tool": "a" * 65}), Err)


def test_oversize_event_is_rejected() -> None:
    names = ["a" * 64] * 200  # within every per-field cap, over the total cap
    result = build(EventKind.CONTEXT_ASSEMBLED, {**VALID[EventKind.CONTEXT_ASSEMBLED], "tools_offered": names})
    assert isinstance(result, Err)
    assert "too large" in result.error.safe_message
    assert len(json.dumps(names)) > MAX_EVENT_DATA_BYTES


def test_tool_arguments_size_and_depth_are_bounded() -> None:
    base = VALID[EventKind.TOOL_INVOKED]
    big = {"k": "x" * 3000}
    assert isinstance(build(EventKind.TOOL_INVOKED, {**base, "arguments": big}), Err)
    deep: object = 1
    for _ in range(20):
        deep = {"a": deep}
    assert isinstance(build(EventKind.TOOL_INVOKED, {**base, "arguments": deep}), Err)


@pytest.mark.parametrize("bad", [{1, 2}, b"bytes", object(), 1 + 2j, math.nan, math.inf])
def test_non_json_value_in_tool_arguments_is_rejected(bad: object) -> None:
    base = VALID[EventKind.TOOL_INVOKED]
    for arguments in ({"v": bad}, {"v": [bad]}, {"v": {"w": bad}}):
        assert isinstance(build(EventKind.TOOL_INVOKED, {**base, "arguments": arguments}), Err)


def test_non_mapping_data_is_rejected() -> None:
    assert isinstance(validate_event_data(EventKind.REPLY_DELTA, [("chars", 1)]), Err)  # type: ignore[arg-type]


# --- envelope: trace id, seq, timestamp, kind -------------------------------


def test_naive_datetime_is_rejected() -> None:
    result = build(EventKind.REPLY_DELTA, None, at=datetime(2025, 1, 1, 12, 0, 0))
    assert isinstance(result, Err)


def test_non_datetime_timestamp_is_rejected() -> None:
    assert isinstance(build(EventKind.REPLY_DELTA, None, at="2025-01-01T00:00:00Z"), Err)


def test_non_utc_aware_datetime_is_normalised_to_utc() -> None:
    plus530 = timezone(timedelta(hours=5, minutes=30))
    local = datetime(2025, 3, 4, 10, 36, 7, 123456, tzinfo=plus530)
    result = build(EventKind.REPLY_DELTA, None, at=local)
    assert isinstance(result, Ok)
    assert result.value.at == local
    assert result.value.at == AT
    assert result.value.at.utcoffset() == timedelta(0)
    assert result.value.at.tzinfo is UTC


@pytest.mark.parametrize("seq", [0, -1, -100, True, 1.0, "1", None])
def test_invalid_seq_is_rejected(seq: object) -> None:
    assert isinstance(build(EventKind.REPLY_DELTA, None, seq=seq), Err)


def test_seq_one_and_large_are_accepted() -> None:
    for seq in (1, 2, 10**9):
        assert isinstance(build(EventKind.REPLY_DELTA, None, seq=seq), Ok)


@pytest.mark.parametrize("trace_id", ["", "has space", "x" * 201, 5, None])
def test_invalid_trace_id_is_rejected(trace_id: object) -> None:
    assert isinstance(build(EventKind.REPLY_DELTA, None, trace_id=trace_id), Err)


def test_unknown_kind_is_rejected() -> None:
    result = make_event("t1", 1, AT, "reply.shout", {"chars": 1})
    assert isinstance(result, Err)
    assert "reply.shout" not in str(result.error)


def test_kind_given_as_its_string_value_is_accepted() -> None:
    result = make_event("t1", 1, AT, "reply.delta", {"chars": 1})
    assert isinstance(result, Ok)
    assert result.value.kind is EventKind.REPLY_DELTA


# --- privacy: no free-text fields -------------------------------------------

_OBJECT_FIELD_ALLOWLIST = {(EventKind.TOOL_INVOKED, "arguments")}


def test_no_schema_field_is_unconstrained_free_text() -> None:
    for kind, specs in EVENT_SCHEMAS.items():
        assert specs, kind
        for spec in specs:
            where = (kind, spec.name)
            assert spec.type in set(FieldType), where
            if spec.type is FieldType.IDENT or spec.type is FieldType.IDENT_LIST:
                assert 0 < spec.max_length <= 200, where
            elif spec.type is FieldType.CODE:
                assert 0 < spec.max_length <= 64, where
            elif spec.type is FieldType.ENUM:
                assert spec.choices, where
                assert all(isinstance(c, str) and 0 < len(c) <= 32 for c in spec.choices), where
            elif spec.type is FieldType.JSON_OBJECT:
                assert where in _OBJECT_FIELD_ALLOWLIST, where
            else:
                assert spec.type in (FieldType.INT, FieldType.NUMBER, FieldType.BOOL), where


def test_there_is_no_text_or_content_field_anywhere() -> None:
    names = {s.name for specs in EVENT_SCHEMAS.values() for s in specs}
    assert not names & {"text", "content", "message", "body", "prompt", "reply", "error", "detail"}


def test_secret_in_unknown_field_is_rejected_and_never_echoed() -> None:
    secret = "sk-" + "Zq7" * 12
    for kind in ALL_KINDS:
        for data in ({**VALID[kind], secret: "x"}, {**VALID[kind], "extra": secret}):
            result = build(kind, data)
            assert isinstance(result, Err)
            _assert_error_is_clean(result.error, secret)


def test_secret_in_overlong_identifier_is_rejected_and_never_echoed() -> None:
    secret = "sk-" + "Qw9" * 80
    cases = [
        (EventKind.TOOL_RESULT, "call_id"),
        (EventKind.MODEL_CALL, "model"),
        (EventKind.HEALTH_CHANGED, "component"),
        (EventKind.TOOL_INVOKED, "tool"),
    ]
    for kind, field in cases:
        result = build(kind, {**VALID[kind], field: secret})
        assert isinstance(result, Err)
        _assert_error_is_clean(result.error, secret)
    result = build(EventKind.REPLY_DELTA, None, trace_id=secret)
    assert isinstance(result, Err)
    _assert_error_is_clean(result.error, secret)


def test_secret_in_closed_set_and_arguments_failures_is_never_echoed() -> None:
    secret = "ghp_" + "Lk3" * 12
    result = build(EventKind.INPUT_RECEIVED, {"chars": 1, "channel": secret})
    assert isinstance(result, Err)
    _assert_error_is_clean(result.error, secret)
    result = build(EventKind.TOOL_INVOKED, {**VALID[EventKind.TOOL_INVOKED], "arguments": {secret: {1, 2}}})
    assert isinstance(result, Err)
    _assert_error_is_clean(result.error, secret)
    result = make_event("t1", 1, AT, secret, {"chars": 1})
    assert isinstance(result, Err)
    _assert_error_is_clean(result.error, secret)


def _assert_error_is_clean(error: ValidationError, secret: str) -> None:
    assert secret not in str(error)
    assert secret not in repr(error)
    assert secret not in error.safe_message
    assert all(secret not in str(a) for a in error.args)


# --- model_call_data --------------------------------------------------------


def _record(outcome: CallOutcome, **kw: object) -> ModelCallRecord:
    fields: dict[str, object] = dict(
        task=ModelTask.CHAT,
        provider="groq",
        model="llama-3.3-70b-versatile",
        fallback=True,
        outcome=outcome,
        error_code=None,
        retryable=None,
        latency_ms=12.5,
        first_event_ms=3.25,
        prompt_tokens=10,
        completion_tokens=5,
        total_tokens=15,
        finish_reason="stop",
    )
    fields.update(kw)
    return ModelCallRecord(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("outcome", list(CallOutcome))
def test_model_call_data_validates_for_every_outcome(outcome: CallOutcome) -> None:
    for kw in (
        {},
        {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None},
        {"first_event_ms": None, "finish_reason": None},
        {"error_code": "rate_limited", "retryable": True},
        {"task": ModelTask.EVALUATION},
    ):
        data = model_call_data(_record(outcome, **kw))
        assert isinstance(data, dict)
        result = make_event("t1", 1, AT, EventKind.MODEL_CALL, data)
        assert isinstance(result, Ok), kw
        assert result.value.data["outcome"] == outcome.value
        assert result.value.data["task"] == (kw.get("task") or ModelTask.CHAT).value  # type: ignore[union-attr]


def test_model_call_data_is_pure_and_matches_record() -> None:
    record = _record(CallOutcome.COMPLETED)
    first = model_call_data(record)
    first["provider"] = "changed"
    second = model_call_data(record)
    assert second["provider"] == "groq"
    assert second["fallback"] is True
    assert second["latency_ms"] == 12.5
    assert set(second) == {s.name for s in EVENT_SCHEMAS[EventKind.MODEL_CALL]}


def test_model_call_data_replaces_an_odd_finish_reason_instead_of_losing_the_event() -> None:
    data = model_call_data(_record(CallOutcome.COMPLETED, finish_reason="free text with spaces"))
    assert data["finish_reason"] == "unrecognised"
    assert isinstance(make_event("t1", 1, AT, EventKind.MODEL_CALL, data), Ok)


# --- immutability -----------------------------------------------------------


def test_event_does_not_change_when_the_source_data_changes() -> None:
    source = copy.deepcopy(VALID[EventKind.TOOL_INVOKED])
    result = make_event("t1", 1, AT, EventKind.TOOL_INVOKED, source)
    assert isinstance(result, Ok)
    event = result.value
    before = event_to_json_dict(event)
    source["tool"] = "other"
    source["arguments"]["names"].append("c")  # type: ignore[index, union-attr]
    source["arguments"]["nested"]["n"] = 99  # type: ignore[index]
    source["arguments"]["new"] = 1  # type: ignore[index]
    assert event_to_json_dict(event) == before


def test_event_data_cannot_be_changed_through_the_event() -> None:
    event = _ok(build(EventKind.TOOL_INVOKED))
    before = event_to_json_dict(event)
    for mutate in (
        lambda: event.data.__setitem__("tool", "x"),  # type: ignore[attr-defined]
        lambda: event.data.__delitem__("tool"),  # type: ignore[attr-defined]
        lambda: event.data["arguments"].__setitem__("detail", False),  # type: ignore[index, attr-defined]
        lambda: event.data["arguments"]["names"].append("c"),  # type: ignore[index, attr-defined]
        lambda: event.data["arguments"]["nested"].__setitem__("n", 0),  # type: ignore[index, attr-defined]
    ):
        try:
            mutate()
        except (TypeError, AttributeError):
            pass
        assert event_to_json_dict(event) == before


def test_serialised_dict_is_a_copy() -> None:
    event = _ok(build(EventKind.CONTEXT_ASSEMBLED))
    before = event_to_json_dict(event)
    out = event_to_json_dict(event)
    out["data"]["tools_offered"].append("zzz")  # type: ignore[index, union-attr]
    out["data"]["messages"] = 999  # type: ignore[index]
    assert event_to_json_dict(event) == before


def test_field_assignment_raises_frozen_instance_error() -> None:
    event = _ok(build(EventKind.REPLY_DELTA))
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.seq = 5  # type: ignore[misc]
    assert event.seq == 1
    with pytest.raises((AttributeError, TypeError)):
        event.unknown_attribute = 1  # type: ignore[attr-defined]
    assert not hasattr(event, "unknown_attribute")
    assert not hasattr(event, "__dict__")


# --- serialisation ----------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_json_round_trip_is_exact_for_every_kind(kind: EventKind) -> None:
    event = _ok(build(kind, None, seq=7))
    wire = event_to_json_dict(event)
    assert wire["schema_version"] == TRACE_SCHEMA_VERSION
    assert wire["at"] == "2025-03-04T05:06:07.123456Z"
    # through real JSON text, as the store will do
    parsed = event_from_json_dict(json.loads(json.dumps(wire)))
    assert isinstance(parsed, Ok)
    assert parsed.value == event
    assert parsed.value.seq == 7
    assert parsed.value.kind is kind
    assert parsed.value.at == AT
    assert parsed.value.at.microsecond == 123456
    assert parsed.value.at.utcoffset() == timedelta(0)
    assert dict(parsed.value.data) == dict(event.data)
    assert event_to_json_dict(parsed.value) == wire


def test_round_trip_keeps_none_values_and_zero_microseconds() -> None:
    at = datetime(2025, 1, 1, 0, 0, 0, 0, tzinfo=UTC)
    data = {**VALID[EventKind.MODEL_CALL], "error_code": None, "first_event_ms": None, "finish_reason": None}
    event = _ok(make_event("t1", 3, at, EventKind.MODEL_CALL, data))
    wire = event_to_json_dict(event)
    assert wire["at"] == "2025-01-01T00:00:00.000000Z"
    assert wire["data"]["error_code"] is None  # type: ignore[index]
    again = _ok(event_from_json_dict(json.loads(json.dumps(wire))))
    assert again == event
    assert again.data["first_event_ms"] is None


def test_round_trip_of_a_normalised_non_utc_timestamp() -> None:
    local = datetime(2025, 12, 31, 23, 59, 59, 999999, tzinfo=timezone(timedelta(hours=-8)))
    event = _ok(make_event("t1", 1, local, EventKind.REPLY_DELTA, {"chars": 1}))
    wire = event_to_json_dict(event)
    assert wire["at"] == "2026-01-01T07:59:59.999999Z"
    assert _ok(event_from_json_dict(wire)).at == local


def test_unknown_schema_version_is_rejected() -> None:
    wire = event_to_json_dict(_ok(build(EventKind.REPLY_DELTA)))
    for version in (0, 2, TRACE_SCHEMA_VERSION + 1, "1", None, True, 1.0):
        assert isinstance(event_from_json_dict({**wire, "schema_version": version}), Err)
    missing = {k: v for k, v in wire.items() if k != "schema_version"}
    assert isinstance(event_from_json_dict(missing), Err)


def test_foreign_kind_is_rejected_on_parse() -> None:
    wire = event_to_json_dict(_ok(build(EventKind.REPLY_DELTA)))
    for kind in ("reply.shout", "", "REPLY.DELTA", 5, None):
        assert isinstance(event_from_json_dict({**wire, "kind": kind}), Err)


def test_parse_validates_through_the_same_path() -> None:
    wire = event_to_json_dict(_ok(build(EventKind.REPLY_DELTA)))
    assert isinstance(event_from_json_dict({**wire, "data": {"chars": 0}}), Err)
    assert isinstance(event_from_json_dict({**wire, "data": {"chars": 1, "text": "hi"}}), Err)
    assert isinstance(event_from_json_dict({**wire, "seq": 0}), Err)
    assert isinstance(event_from_json_dict({**wire, "data": []}), Err)
    assert isinstance(event_from_json_dict({**wire, "extra": 1}), Err)
    assert isinstance(event_from_json_dict([]), Err)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "stamp",
    [
        "2025-03-04T05:06:07Z",
        "2025-03-04T05:06:07.123Z",
        "2025-03-04T05:06:07.123456+00:00",
        "2025-03-04 05:06:07.123456Z",
        "2025-13-04T05:06:07.123456Z",
        "2025-03-04T05:06:07.123456",
        "",
        5,
        None,
    ],
)
def test_parse_rejects_any_other_timestamp_form(stamp: object) -> None:
    wire = event_to_json_dict(_ok(build(EventKind.REPLY_DELTA)))
    assert isinstance(event_from_json_dict({**wire, "at": stamp}), Err)


def test_trace_event_is_a_frozen_slotted_dataclass() -> None:
    assert dataclasses.is_dataclass(TraceEvent)
    assert hasattr(TraceEvent, "__slots__")
    assert [f.name for f in dataclasses.fields(TraceEvent)] == ["trace_id", "seq", "at", "kind", "data"]


def _ok(result):  # type: ignore[no-untyped-def]
    assert isinstance(result, Ok), result
    return result.value

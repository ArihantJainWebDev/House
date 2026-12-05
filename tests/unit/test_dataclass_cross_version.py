"""Version-independent contract for the project's frozen, slotted dataclasses.

Background: on CPython <= 3.12 the ``__setattr__`` generated for a
``@dataclass(frozen=True, slots=True)`` class refers to the class as it was
before ``slots=True`` rebuilt it. Assigning a name that is NOT a field then
raises ``TypeError`` ("super(type, obj): obj must be an instance or subtype of
type") where 3.13+ raises ``AttributeError``. Assigning a real field raises
``FrozenInstanceError`` on every version.

So the stable contract, pinned here, is:
  (a) assigning a real field raises ``dataclasses.FrozenInstanceError``;
  (b) assigning an unknown name raises ``AttributeError`` or ``TypeError`` and
      the name is not set;
  (c) instances have no ``__dict__``.

A test written as ``pytest.raises(AttributeError)`` (or ``FrozenInstanceError``)
for an unknown name passes on 3.13+ and fails on 3.12 with that ``TypeError``.
That is what broke CI on 3.12. This module cannot fail on 3.14 for that old
assertion style; its guard value is on the 3.12 CI job.

To cover a new frozen slotted type, add one instance to ``INSTANCES``.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

import pytest

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode
from mellow.domain.providers.layer import CallOutcome, ModelCallRecord
from mellow.domain.providers.selection import Exhausted, FailFast, TryNext
from mellow.domain.trace.events import EventKind, make_event
from mellow.ports.chat_model import ErrorEvent, ModelRef, ModelTask

_REF = ModelRef("groq", "m-a")
_ERROR = ProviderError.of(ProviderErrorCode.TIMEOUT, "groq", "m-a")
_TRACE_EVENT = make_event(
    "t1", 1, datetime(2025, 1, 1, tzinfo=UTC), EventKind.REPLY_DELTA, {"chars": 1}
)
assert not hasattr(_TRACE_EVENT, "error")  # an Ok result, not an Err

INSTANCES: list[object] = [
    ErrorEvent("auth", "provider rejected credentials", False),
    _REF,
    TryNext(index=0, ref=_REF, fallback=False),
    FailFast(error=_ERROR, attempts=(_ERROR,)),
    Exhausted(error=_ERROR, attempts=(_ERROR,)),
    _ERROR,
    _TRACE_EVENT.value,  # type: ignore[union-attr]
    ModelCallRecord(
        task=ModelTask.CHAT,
        provider="groq",
        model="m-a",
        fallback=False,
        outcome=next(iter(CallOutcome)),
        error_code=None,
        retryable=None,
        latency_ms=1.0,
        first_event_ms=None,
        prompt_tokens=None,
        completion_tokens=None,
        total_tokens=None,
        finish_reason=None,
    ),
]


def _ids(value: object) -> str:
    return type(value).__name__


@pytest.mark.parametrize("obj", INSTANCES, ids=_ids)
def test_real_field_assignment_raises_frozen_instance_error(obj: object) -> None:
    name = dataclasses.fields(obj)[0].name  # type: ignore[arg-type]
    before = getattr(obj, name)
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(obj, name, None)
    assert getattr(obj, name) == before


@pytest.mark.parametrize("obj", INSTANCES, ids=_ids)
def test_unknown_attribute_is_rejected_and_not_set(obj: object) -> None:
    with pytest.raises((AttributeError, TypeError)):
        obj.unknown_attribute = 1  # type: ignore[attr-defined]
    assert not hasattr(obj, "unknown_attribute")


@pytest.mark.parametrize("obj", INSTANCES, ids=_ids)
def test_instances_have_no_dict(obj: object) -> None:
    assert not hasattr(obj, "__dict__")

"""Closed, safe failure vocabulary for the M03 self-awareness domain.

A ``LearningFailure`` can only be constructed from a ``FailureCode``.  The
rendered message comes from the fixed table below, so trace text, secrets,
feedback payloads, and arbitrary exception text cannot enter an Owner-facing
error by accident.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from mellow.shared.errors import MellowError


class FailureCode(StrEnum):
    """Stable failure codes used by M03 domain operations."""

    VALIDATION = "self_awareness_validation"
    STORAGE = "self_awareness_storage"
    NOT_FOUND = "self_awareness_not_found"
    CONFLICT = "self_awareness_conflict"
    TRACE_UNAVAILABLE = "self_awareness_trace_unavailable"
    EVALUATION_HISTORY = "self_awareness_evaluation_history"
    GATE_REJECTED = "self_awareness_gate_rejected"
    SETTING_RANGE = "self_awareness_setting_range"
    CONFIGURATION = "self_awareness_configuration"
    UNKNOWN = "self_awareness_unknown"


_MESSAGES = MappingProxyType(
    {
        FailureCode.VALIDATION: "The self-awareness request is invalid.",
        FailureCode.STORAGE: "The self-awareness store operation failed.",
        FailureCode.NOT_FOUND: "The requested self-awareness item was not found.",
        FailureCode.CONFLICT: "The self-awareness operation conflicts with current state.",
        FailureCode.TRACE_UNAVAILABLE: "The trace for that reply is unavailable.",
        FailureCode.EVALUATION_HISTORY: "The evaluation history is unavailable.",
        FailureCode.GATE_REJECTED: "The learned change was rejected by the evaluation gate.",
        FailureCode.SETTING_RANGE: "The setting value is outside its validated range.",
        FailureCode.CONFIGURATION: "The self-awareness configuration is invalid.",
        FailureCode.UNKNOWN: "The self-awareness operation failed.",
    }
)

SAFE_MESSAGES = frozenset(_MESSAGES.values())


def _rebuild_learning_failure(code: str, safe_message: str) -> LearningFailure:
    """Restore only the public safe fields of a pickled failure."""
    obj = LearningFailure.__new__(LearningFailure)
    Exception.__init__(obj, code, safe_message)
    obj._code = code
    obj._safe_message = safe_message
    obj._detail = None
    obj._failure_code = FailureCode(code)
    return obj


def safe_message_for(code: FailureCode) -> str:
    """Return the fixed message for a typed code."""
    if not isinstance(code, FailureCode):
        raise TypeError("code must be a FailureCode")
    return _MESSAGES[code]


class LearningFailure(MellowError):
    """Expected M03 failure with a code and fixed safe message."""

    default_code = FailureCode.UNKNOWN.value

    def __init__(self, code: FailureCode, *, detail: object | None = None) -> None:
        if not isinstance(code, FailureCode):
            raise TypeError("code must be a FailureCode")
        super().__init__(safe_message_for(code), code=code.value, detail=detail)
        self._failure_code = code

    @property
    def failure_code(self) -> FailureCode:
        return self._failure_code

    def __reduce__(self) -> tuple[object, ...]:
        return (_rebuild_learning_failure, (self.code, self.safe_message))


@dataclass(frozen=True, slots=True)
class Failure:
    """Serializable expected failure value for ports that return results."""

    code: FailureCode
    safe_message: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, FailureCode):
            raise TypeError("code must be a FailureCode")
        expected = safe_message_for(self.code)
        if self.safe_message != expected:
            raise ValueError("safe_message must come from the fixed failure table")

    @classmethod
    def from_code(cls, code: FailureCode) -> Failure:
        return cls(code=code, safe_message=safe_message_for(code))

    def __str__(self) -> str:
        return f"{self.code.value}: {self.safe_message}"

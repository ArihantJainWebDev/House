"""Sensitivity classification and routing boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from mellow.memory.types import SensitivityClass


@dataclass(frozen=True, slots=True)
class SensitivityDecision:
    """Safe classification result; it never carries the classified value."""

    classification: SensitivityClass
    route_local: bool
    redacted: bool
    category: str


class SensitivityGate(Protocol):
    """Fail-closed gate used before hosted calls and memory persistence.

    ``assess`` classifies content and decides the route.  ``redact`` returns a
    redacted representation whose sensitive spans are replaced by typed
    placeholders.  ``redact_value`` applies the same redaction recursively to
    JSON-like values before they enter a trace.  Uncertainty in any operation
    must fail closed: content must not be delivered optimistically to a
    Hosted Model.
    """

    def assess(self, content: str) -> SensitivityDecision: ...

    def redact(self, content: str) -> str: ...

    def redact_value(self, value: object) -> object: ...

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
    """Fail-closed gate used before hosted calls and memory persistence."""

    def assess(self, content: str) -> SensitivityDecision: ...

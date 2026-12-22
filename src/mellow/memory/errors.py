"""Closed, safe failure vocabulary for the M02 memory domain.

A ``MemoryFailure`` can only be constructed from a ``FailureCode``.  The
rendered message comes from the fixed table below, so provider bodies,
credentials, plaintext memory, and arbitrary exception text cannot enter an
Owner-facing error by accident.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from mellow.shared.errors import MellowError


class FailureCode(StrEnum):
    """Stable failure codes used by M02 domain operations."""

    VALIDATION = "memory_validation"
    STORAGE = "memory_storage"
    ENCRYPTION = "memory_encryption"
    KEY_UNAVAILABLE = "memory_key_unavailable"
    AUTHENTICATION = "memory_authentication"
    MIGRATION = "memory_migration"
    EXTRACTION = "memory_extraction"
    INDEX = "memory_index"
    BACKUP = "memory_backup"
    RESTORE = "memory_restore"
    ROUTING = "memory_routing"
    SENSITIVITY = "memory_sensitivity"
    QUOTA = "memory_quota"
    NOT_FOUND = "memory_not_found"
    CONFLICT = "memory_conflict"
    PRIVATE_MODE = "memory_private_mode"
    CONFIGURATION = "memory_configuration"
    UNKNOWN = "memory_unknown"


MemoryFailureCode = FailureCode

_MESSAGES = MappingProxyType(
    {
        FailureCode.VALIDATION: "The memory request is invalid.",
        FailureCode.STORAGE: "The memory store operation failed.",
        FailureCode.ENCRYPTION: "The memory encryption operation failed.",
        FailureCode.KEY_UNAVAILABLE: "The memory encryption key is unavailable.",
        FailureCode.AUTHENTICATION: "The memory data failed authentication.",
        FailureCode.MIGRATION: "The memory store migration failed.",
        FailureCode.EXTRACTION: "Memory extraction failed.",
        FailureCode.INDEX: "The memory retrieval index is unavailable.",
        FailureCode.BACKUP: "The memory backup could not be verified.",
        FailureCode.RESTORE: "The memory backup could not be restored.",
        FailureCode.ROUTING: "No suitable model route is available.",
        FailureCode.SENSITIVITY: "The content requires local handling.",
        FailureCode.QUOTA: "The provider quota operation failed.",
        FailureCode.NOT_FOUND: "The requested memory item was not found.",
        FailureCode.CONFLICT: "The memory operation conflicts with current state.",
        FailureCode.PRIVATE_MODE: "The operation is unavailable in Private Mode.",
        FailureCode.CONFIGURATION: "The memory configuration is invalid.",
        FailureCode.UNKNOWN: "The memory operation failed.",
    }
)

SAFE_MESSAGES = frozenset(_MESSAGES.values())


def _rebuild_memory_failure(code: str, safe_message: str) -> MemoryFailure:
    """Restore only the public safe fields of a pickled failure."""
    obj = MemoryFailure.__new__(MemoryFailure)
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


class MemoryFailure(MellowError):
    """Expected M02 failure with a code and fixed safe message."""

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
        return (_rebuild_memory_failure, (self.code, self.safe_message))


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

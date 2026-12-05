"""Typed error hierarchy that is safe to print by construction.

``str``, ``repr``, ``args`` and pickled form carry only the stable ``code``
and the ``safe_message``. An error may hold a private ``detail`` for internal
debugging; it is reachable only through the ``detail`` property and is never
rendered or serialised. Callers must never put a provider body, key, token or
header into ``code`` or ``safe_message``.
"""

from __future__ import annotations

from typing import Any

INTERNAL_ERROR_PREFIX = "internal error"


def _rebuild(cls: type[MellowError], code: str, safe_message: str) -> MellowError:
    """Pickle helper: restore an error without its private detail."""
    obj = cls.__new__(cls)
    Exception.__init__(obj, code, safe_message)
    obj._code = code
    obj._safe_message = safe_message
    obj._detail = None
    return obj


class MellowError(Exception):
    """Base error with a stable machine code and a safe, printable message."""

    default_code: str = "mellow_error"

    def __init__(
        self,
        safe_message: str,
        *,
        code: str | None = None,
        detail: object | None = None,
    ) -> None:
        resolved = self.default_code if code is None else code
        super().__init__(resolved, safe_message)
        self._code = resolved
        self._safe_message = safe_message
        self._detail = detail

    @property
    def code(self) -> str:
        return self._code

    @property
    def safe_message(self) -> str:
        return self._safe_message

    @property
    def detail(self) -> object | None:
        """Private debugging detail. Never rendered, never pickled."""
        return self._detail

    def __str__(self) -> str:
        return f"{self._code}: {self._safe_message}"

    def __repr__(self) -> str:
        return f"{type(self).__name__}(code={self._code!r}, safe_message={self._safe_message!r})"

    def __reduce__(self) -> tuple[Any, ...]:
        return (_rebuild, (type(self), self._code, self._safe_message))


class ConfigurationError(MellowError):
    """Invalid or missing configuration."""

    default_code = "configuration_error"


class ValidationError(MellowError):
    """Input failed validation."""

    default_code = "validation_error"


class InternalError(MellowError):
    """Marker for an unexpected exception reported at the request boundary.

    ``safe_message`` always starts with ``INTERNAL_ERROR_PREFIX`` so tests can
    detect it.
    """

    default_code = "internal_error"

    def __init__(
        self,
        safe_message: str = "",
        *,
        code: str | None = None,
        detail: object | None = None,
    ) -> None:
        if not safe_message.startswith(INTERNAL_ERROR_PREFIX):
            safe_message = (
                f"{INTERNAL_ERROR_PREFIX}: {safe_message}" if safe_message else INTERNAL_ERROR_PREFIX
            )
        super().__init__(safe_message, code=code, detail=detail)

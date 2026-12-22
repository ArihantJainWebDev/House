"""Credential-shaped patterns shared by the trace guard and Sensitivity Gate.

Pure standard-library constants: no project imports, no I/O, no mutable state.
The trace redaction guard and the M02 Sensitivity Gate both use these shapes so
a value one boundary catches is also caught before a Hosted Model call or
memory persistence.
"""

from __future__ import annotations

import re
from typing import Final

AUTHORIZATION_HEADER: Final = "authorization_header"
CREDENTIAL_PATTERN: Final = "credential_pattern"

CREDENTIAL_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    # Header lines: the whole line from the header name to the end of line.
    (
        AUTHORIZATION_HEADER,
        re.compile(
            r"\b(?:proxy-authorization|authorization|x-api-key|api-key)[ \t]*:[^\r\n]*",
            re.IGNORECASE,
        ),
    ),
    # "Bearer <token>". Case-insensitive; the token needs 8+ token characters.
    (AUTHORIZATION_HEADER, re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}", re.IGNORECASE)),
    # "Basic <base64>". Case-sensitive, and the token must hold something other
    # than lower-case letters after its first character, so prose such as
    # "basic requirements" and "Basic understanding" is left alone.
    (
        AUTHORIZATION_HEADER,
        re.compile(r"\bBasic\s+[A-Za-z0-9+/][a-z]*[A-Z0-9+/=][A-Za-z0-9+/=]{6,}"),
    ),
    # Provider key shapes, the same set the repository secret scan uses.
    (CREDENTIAL_PATTERN, re.compile(r"gsk_[A-Za-z0-9]{20,}")),
    (CREDENTIAL_PATTERN, re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}")),
    (CREDENTIAL_PATTERN, re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9]{32,}")),
    (CREDENTIAL_PATTERN, re.compile(r"nvapi-[A-Za-z0-9_\-]{20,}")),
    (CREDENTIAL_PATTERN, re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (CREDENTIAL_PATTERN, re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{20,}")),
    (CREDENTIAL_PATTERN, re.compile(r"(?<![A-Za-z0-9])hf_[A-Za-z0-9]{20,}")),
    # PEM private key: through the END line, or to the end of the text.
    (
        CREDENTIAL_PATTERN,
        re.compile(
            r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"
            r"(?:.*?-----END (?:[A-Z ]+ )?PRIVATE KEY-----|.*)",
            re.DOTALL,
        ),
    ),
)



def credential_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Return the immutable credential-shaped ``(category, pattern)`` pairs."""
    return CREDENTIAL_PATTERNS


__all__ = [
    "AUTHORIZATION_HEADER",
    "CREDENTIAL_PATTERN",
    "CREDENTIAL_PATTERNS",
    "credential_patterns",
]

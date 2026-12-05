"""Redaction guard: strip secrets from event data before it leaves the emitter.

Requirements 4.5 and 6.6: plaintext credentials, authorization headers and raw
provider bodies never enter the trace. The emitter (task 3.4) runs
``Redactor.redact`` over each event's ``data`` before persistence or
publication. The function is pure: no I/O, no clock, no randomness, no logging,
and no module-level mutable state. It never mutates its input and returns new
plain containers (``dict`` / ``list``).

What is removed
---------------
Applied in this order, so a configured key is reported as ``configured_secret``:

1. Configured secrets (case-sensitive substring) in any string value or
   dictionary key at any depth, in three forms: plain, URL-quoted
   (``urllib.parse.quote(secret, safe="")``) and JSON-escaped (with and without
   ``\\uXXXX`` escaping). Other encodings (base64, hex, split or obfuscated
   copies) are NOT covered. The matched span is replaced.
2. Credential-shaped patterns (``_PATTERNS``): header lines, ``Bearer``/``Basic``
   values, the provider key shapes the repository secret scan uses, and PEM
   private key blocks. The matched span is replaced.
3. Dictionary keys (case-insensitive, any depth) in ``HEADER_KEYS`` have the
   whole value replaced (category ``authorization_header``). Keys in
   ``BODY_KEYS`` have the whole value replaced (category ``provider_body``): the
   trace never stores raw provider bodies.

Replacement text is a fixed placeholder ``[redacted:<category>]``. A result
carries counts and category names only, never matched text or positions.

Short secrets (decision)
------------------------
A secret shorter than ``MIN_SECRET_LENGTH`` (8) cannot be replaced as a plain
substring without destroying ordinary text (a 3-letter secret sits inside many
words). Ignoring it would leak it. Refusing to build would turn a weak
configuration into an outage. So the redactor keeps it, counts it in
``rejected_short_secrets`` (a count, never the values) and redacts it only as a
whole token: a match must not be preceded or followed by an ASCII letter or
digit. ``abc12`` is redacted in ``key=abc12`` and left alone in ``abc123``.
This misses a short secret glued to other alphanumerics; use a longer secret.
An empty string matches nothing and is counted as rejected.

Non-JSON and bounds (decision)
------------------------------
Only ``None``, ``bool``, ``int``, ``float``, ``str``, ``Mapping`` and
non-string ``Sequence`` values are accepted. Anything else (sets, bytes,
objects) is replaced by ``[redacted:non_json]`` and counted, because an
unexpected object could carry a secret in its ``repr``. A non-string mapping key
is replaced the same way. Containers deeper than ``MAX_DEPTH`` become
``[redacted:too_deep]`` and, once ``MAX_NODES`` values have been visited, every
further value becomes ``[redacted:too_large]``. A cyclic structure therefore
terminates. If two keys become equal after redaction the later one gets a
``#2``, ``#3`` ... suffix so no entry is lost.

Placeholders are skipped by the secret matcher and match no pattern, so
``redact(redact(x).data).data == redact(x).data``.

Not leaking the secrets the redactor holds
------------------------------------------
``Redactor`` uses ``__slots__`` (no ``__dict__``), a safe ``repr``/``str``
(``Redactor(secrets=<n>)``), refuses attribute assignment, and refuses pickling
and copying (``__reduce__`` raises ``TypeError``). Python cannot hide attributes
from code that reaches into the private slot of a live object; the guarantee is
about repr, str, logging, pickling and serialisation.

Bootstrap builds one ``Redactor`` from the plain values of its ``Secret``
wrappers and passes it to the emitter. This module does not import
``bootstrap``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, NoReturn
from urllib.parse import quote

from mellow.domain.trace.events import JsonValue

MIN_SECRET_LENGTH: Final = 8
"""Secrets shorter than this are redacted as whole tokens only."""

MAX_DEPTH: Final = 32
"""Containers nested deeper than this are replaced."""

MAX_NODES: Final = 10_000
"""Values visited per ``redact`` call; later ones are replaced."""

CONFIGURED_SECRET: Final = "configured_secret"
CREDENTIAL_PATTERN: Final = "credential_pattern"
AUTHORIZATION_HEADER: Final = "authorization_header"
PROVIDER_BODY: Final = "provider_body"
NON_JSON: Final = "non_json"
TOO_DEEP: Final = "too_deep"
TOO_LARGE: Final = "too_large"

HEADER_KEYS: Final = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "api_key",
        "apikey",
        "cookie",
        "set-cookie",
        "password",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "client_secret",
    }
)
"""Lower-case dictionary keys whose whole value is replaced (``authorization_header``)."""

BODY_KEYS: Final = frozenset(
    {
        "body",
        "headers",
        "response",
        "request",
        "raw",
        "raw_body",
        "response_body",
        "response_text",
    }
)
"""Lower-case dictionary keys whose whole value is replaced (``provider_body``)."""


def placeholder(category: str) -> str:
    """The fixed replacement text for a category."""
    return f"[redacted:{category}]"


_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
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

_PLACEHOLDER_RE: Final = r"\[redacted:[a-z_]+\]"


@dataclass(frozen=True, slots=True)
class RedactionResult:
    """Redacted data plus how much was removed. No matched text, no positions."""

    data: dict[str, JsonValue]
    redactions: int
    categories: tuple[str, ...]


class _Run:
    """Per-call counters. Local to one ``redact`` call."""

    __slots__ = ("categories", "nodes", "redactions")

    def __init__(self) -> None:
        self.nodes = 0
        self.redactions = 0
        self.categories: set[str] = set()

    def record(self, category: str, count: int = 1) -> None:
        if count:
            self.redactions += count
            self.categories.add(category)


def _forms(secret: str) -> set[str]:
    return {
        secret,
        quote(secret, safe=""),
        json.dumps(secret)[1:-1],
        json.dumps(secret, ensure_ascii=False)[1:-1],
    }


def _alternation(forms: set[str]) -> str:
    return "|".join(re.escape(f) for f in sorted(forms, key=lambda f: (-len(f), f)) if f)


class Redactor:
    """Immutable redaction guard built once from the configured secret values."""

    __slots__ = ("_matcher", "_rejected_short", "_secret_count")

    _matcher: re.Pattern[str] | None
    _rejected_short: int
    _secret_count: int

    def __init__(self, secrets: Iterable[str] | None = None) -> None:
        distinct: set[str] = set()
        for secret in secrets or ():
            if not isinstance(secret, str):
                raise TypeError("secrets must be strings")
            distinct.add(secret)
        long_forms: set[str] = set()
        short_forms: set[str] = set()
        rejected = 0
        for secret in distinct:
            if len(secret) < MIN_SECRET_LENGTH:
                rejected += 1
            if not secret:
                continue
            (long_forms if len(secret) >= MIN_SECRET_LENGTH else short_forms).update(
                _forms(secret)
            )
        parts = [f"(?P<ph>{_PLACEHOLDER_RE})"]
        if long_forms:
            parts.append(f"(?P<long>{_alternation(long_forms)})")
        if short_forms:
            parts.append(
                f"(?<![A-Za-z0-9])(?P<short>{_alternation(short_forms)})(?![A-Za-z0-9])"
            )
        matcher = re.compile("|".join(parts)) if len(parts) > 1 else None
        object.__setattr__(self, "_matcher", matcher)
        object.__setattr__(self, "_rejected_short", rejected)
        object.__setattr__(self, "_secret_count", len(distinct))

    @property
    def rejected_short_secrets(self) -> int:
        """How many configured secrets were shorter than ``MIN_SECRET_LENGTH``."""
        return self._rejected_short

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError("Redactor is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError("Redactor is immutable")

    def __repr__(self) -> str:
        return f"Redactor(secrets={self._secret_count})"

    __str__ = __repr__

    def __reduce__(self) -> NoReturn:
        raise TypeError("Redactor holds secrets and cannot be pickled or copied")

    def redact(self, data: Mapping[str, JsonValue]) -> RedactionResult:
        """Return a redacted copy of ``data``. The input is never modified."""
        if not isinstance(data, Mapping):
            raise TypeError("data must be a mapping")
        run = _Run()
        out = self._walk(data, 0, run)
        assert isinstance(out, dict)  # a Mapping root always rebuilds as a dict
        return RedactionResult(out, run.redactions, tuple(sorted(run.categories)))

    # -- internals ---------------------------------------------------------

    def _flag(self, run: _Run, category: str) -> str:
        run.record(category)
        return placeholder(category)

    def _text(self, text: str, run: _Run) -> str:
        text = str(text)
        matcher = self._matcher
        if matcher is not None:
            hits = 0

            def swap(match: re.Match[str]) -> str:
                nonlocal hits
                if match.group("ph") is not None:
                    return match.group(0)
                hits += 1
                return placeholder(CONFIGURED_SECRET)

            text = matcher.sub(swap, text)
            run.record(CONFIGURED_SECRET, hits)
        for category, pattern in _PATTERNS:
            text, count = pattern.subn(placeholder(category), text)
            run.record(category, count)
        return text

    def _walk(self, value: object, depth: int, run: _Run) -> JsonValue:
        run.nodes += 1
        if run.nodes > MAX_NODES:
            return self._flag(run, TOO_LARGE)
        if value is None:
            return None
        if isinstance(value, bool):
            return bool(value)
        if isinstance(value, int):
            return int(value)
        if isinstance(value, float):
            return float(value)
        if isinstance(value, str):
            return self._text(value, run)
        is_map = isinstance(value, Mapping)
        is_seq = isinstance(value, Sequence) and not isinstance(
            value, (bytes, bytearray, memoryview)
        )
        if not (is_map or is_seq):
            return self._flag(run, NON_JSON)
        if depth > MAX_DEPTH:
            return self._flag(run, TOO_DEEP)
        if isinstance(value, Mapping):
            return self._walk_mapping(value, depth, run)
        assert isinstance(value, Sequence)
        return [self._walk(item, depth + 1, run) for item in value]

    def _walk_mapping(
        self, value: Mapping[object, object], depth: int, run: _Run
    ) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {}
        for key, item in value.items():
            new_item: JsonValue
            if isinstance(key, str):
                new_key = self._text(key, run)
                lowered = key.lower()
                if lowered in HEADER_KEYS:
                    new_item = self._flag(run, AUTHORIZATION_HEADER)
                elif lowered in BODY_KEYS:
                    new_item = self._flag(run, PROVIDER_BODY)
                else:
                    new_item = self._walk(item, depth + 1, run)
            else:
                new_key = self._flag(run, NON_JSON)
                new_item = self._walk(item, depth + 1, run)
            unique, suffix = new_key, 2
            while unique in out:
                unique = f"{new_key}#{suffix}"
                suffix += 1
            out[unique] = new_item
        return out


def contains_secret_shape(text: str) -> bool:
    """True if ``text`` matches any credential-shaped pattern. For tests and checks."""
    return any(pattern.search(text) for _, pattern in _PATTERNS)

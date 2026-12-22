"""Configured sensitivity detection and typed redaction.

The gate is the M02 enforcement point for Requirement 5: Sensitive Data stays
on the machine.  It runs before Hosted Model calls and before memory
persistence for requests, context, Tool results, and Screen Observations.
Nothing here imports an adapter, a model, a store, or a trace store: the gate
is pure decision logic built once from configured categories and values, and
it emits its decisions through an injected :class:`TraceSink` when one is
supplied.

Categories
----------

The three default categories use fixed credential- and identifier-shaped
patterns.  The credential shapes are shared with the trace redaction guard so
a value another boundary would catch is caught here first:

* ``credentials``: authorization headers, bearer/basic values, provider key
  shapes, PEM private keys, and ``password``/``secret``/``api key``-style
  label assignments.
* ``authentication``: authentication-material label assignments.
* ``private_identifiers``: private-identifier, SSN and credit-card label
  assignments.

The Owner may designate additional categories through
``Settings.sensitivity_categories`` (Requirement 5.5).  An added category
receives the same protection as a default one: it is matched as a label
assignment (``financial: ...``) and the gate also accepts explicit
``designated_values`` pairs where an Owner-designated value is matched as a
whole token.  Configured secret values (for example API keys) are matched as
substrings and treated as ``credentials``.

Decisions and redaction
-----------------------

``assess`` never carries the classified value:

* normal content: ``NORMAL``, hosted route, not redacted;
* detected content: ``SECRET`` for credentials/authentication and
  ``SENSITIVE`` for private identifiers and Owner categories, with
  ``route_local=True`` and ``redacted=True`` — the gate can replace the
  sensitive spans with a typed ``[redacted:<category>]`` placeholder;
* unclassifiable content (non-string, NUL bytes, detector failure):
  ``SENSITIVE`` with ``route_local=True`` and ``redacted=False`` — no
  redaction is offered, so callers must fail closed to local handling.

Fail-closed
-----------

Uncertainty never sends content optimistically to a Hosted Model.  An unsafe
category name or designated value fails at construction time (start-up), and
every classification failure inside ``assess`` becomes the safe sensitive/
local decision instead of an exception.  ``redact`` returns a fixed
``[redacted:sensitive]`` placeholder when it cannot redact safely.

Trace events
------------

Each ``assess`` may publish one ``memory.sensitivity_decision`` event through
the optional sink.  The payload carries only the category name, route, and
redaction state — never the classified value, the input, or a position
(Requirement 5.4).  The event has the same ``kind``/``data`` shape as the
Private Mode event and is safe to publish before the trace domain is involved.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from mellow.memory.types import SensitivityClass
from mellow.ports.privacy import SensitivityDecision
from mellow.shared.credential_patterns import (
    AUTHORIZATION_HEADER,
    CREDENTIAL_PATTERN,
    credential_patterns,
)

if TYPE_CHECKING:
    from mellow.ports.trace import TraceSink

SENSITIVITY_DECISION_EVENT: Final[str] = "memory.sensitivity_decision"

CREDENTIALS_CATEGORY: Final = "credentials"
AUTHENTICATION_CATEGORY: Final = "authentication"
PRIVATE_IDENTIFIERS_CATEGORY: Final = "private_identifiers"
UNCLASSIFIED_CATEGORY: Final = "unclassified"
DEFAULT_CATEGORIES: Final = (
    CREDENTIALS_CATEGORY,
    AUTHENTICATION_CATEGORY,
    PRIVATE_IDENTIFIERS_CATEGORY,
)

ROUTE_LOCAL: Final = "local"
ROUTE_HOSTED: Final = "hosted"

UNREDACTABLE_PLACEHOLDER: Final = "[redacted:sensitive]"
"""Fixed replacement when no typed redaction can be produced."""

MAX_CATEGORY_LENGTH: Final = 64
_CATEGORY_CODE_RE: Final = re.compile(r"[a-z0-9][a-z0-9_.\-]*")

# Label assignments use the same vocabulary as the store plaintext guard.
_LABEL_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        CREDENTIALS_CATEGORY,
        re.compile(
            r"\b(?:password|passwd|secret|api[ _-]?key|access[ _-]?token|"
            r"private[ _-]?key|bearer)[ \t]*[:=][ \t]*\S+",
            re.IGNORECASE,
        ),
    ),
    (
        AUTHENTICATION_CATEGORY,
        re.compile(
            r"\b(?:authentication[ _-]?material|auth[ _-]?material)[ \t]*[:=][ \t]*\S+",
            re.IGNORECASE,
        ),
    ),
    (
        PRIVATE_IDENTIFIERS_CATEGORY,
        re.compile(
            r"\b(?:private[ _-]?identifier|ssn|social[ _-]?security[ _-]?number|"
            r"credit[ _-]?card)[ \t]*[:=][ \t]*\S+",
            re.IGNORECASE,
        ),
    ),
    # Fictional planted fixture shapes: the same shapes the store guard
    # rejects, so offline tests exercise the gate without real secrets.
    (
        CREDENTIALS_CATEGORY,
        re.compile(r"\bfictional-credential-[a-z0-9_-]+\b", re.IGNORECASE),
    ),
    (
        AUTHENTICATION_CATEGORY,
        re.compile(r"\bfictional-auth-material-[a-z0-9_-]+\b", re.IGNORECASE),
    ),
    (
        PRIVATE_IDENTIFIERS_CATEGORY,
        re.compile(r"\bfictional-owner-id-[a-z0-9_-]+\b", re.IGNORECASE),
    ),
)

_SECRET_CATEGORIES: Final = frozenset({CREDENTIALS_CATEGORY, AUTHENTICATION_CATEGORY})
_PLACEHOLDER_SPAN_RE: Final = re.compile(r"\[redacted:[a-z0-9][a-z0-9_.\-]*\]")


class SensitivityCategoryError(ValueError):
    """A configured category name or designated value cannot be used safely."""


def _placeholder(category: str) -> str:
    return f"[redacted:{category}]"


def _check_category(name: object) -> str:
    if not isinstance(name, str) or not name or len(name) > MAX_CATEGORY_LENGTH:
        raise SensitivityCategoryError("category names must be non-empty short strings")
    if _CATEGORY_CODE_RE.fullmatch(name) is None:
        raise SensitivityCategoryError("category names must be safe lowercase codes")
    return name


def _label_pattern(category: str) -> re.Pattern[str]:
    """Owner-added categories detect their own label assignments."""
    return re.compile(
        r"\b" + re.escape(category) + r"[ \t]*[:=][ \t]*\S+", re.IGNORECASE
    )


def _whole_token(value: str) -> re.Pattern[str]:
    return re.compile(
        r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])"
    )


@dataclass(frozen=True, slots=True)
class SensitivityTraceEvent:
    """Safe Trace Stream event for one sensitivity decision.

    ``data`` carries only the category name, route, and redaction state.  It
    never carries the classified value, the input, or a matched position.
    """

    category: str
    route: str
    redacted: bool

    @property
    def kind(self) -> str:
        return SENSITIVITY_DECISION_EVENT

    @property
    def event_type(self) -> str:
        """Alias used by TraceSink consumers that name event kinds explicitly."""
        return SENSITIVITY_DECISION_EVENT

    @property
    def data(self) -> MappingProxyType:
        """Return only safe, serialisable decision metadata."""
        return MappingProxyType(
            {
                "category": self.category,
                "route": self.route,
                "redacted": self.redacted,
            }
        )


class ConfiguredSensitivityGate:
    """Fail-closed gate used before hosted calls and memory persistence.

    Built once from the configured category names and Owner-designated values.
    Default categories are always protected; an added category receives the
    same protection (Requirement 5.5).  Construction validates the
    configuration eagerly: an unsafe category name or designated value fails
    at start-up rather than at classification time.
    """

    __slots__ = ("_categories", "_detectors", "_secrets", "_sink")

    def __init__(
        self,
        categories: Iterable[str] = DEFAULT_CATEGORIES,
        *,
        configured_secrets: Iterable[str] = (),
        designated_values: Iterable[tuple[str, str]] = (),
        trace_sink: "TraceSink | None" = None,
    ) -> None:
        if isinstance(categories, str):
            raise SensitivityCategoryError("categories must be a sequence of names")
        if isinstance(configured_secrets, str):
            raise SensitivityCategoryError("configured secrets must be a sequence")
        if isinstance(designated_values, str):
            raise SensitivityCategoryError("designated values must be pairs")
        ordered: list[str] = []
        seen: set[str] = set()
        for name in tuple(DEFAULT_CATEGORIES) + tuple(categories):
            checked = _check_category(name)
            if checked not in seen:
                seen.add(checked)
                ordered.append(checked)
        detectors: list[tuple[str, re.Pattern[str]]] = [
            (CREDENTIALS_CATEGORY, pattern)
            for _category, pattern in credential_patterns()
            if _category in {AUTHORIZATION_HEADER, CREDENTIAL_PATTERN}
        ]
        detectors.extend(_LABEL_PATTERNS)
        for name in ordered:
            if name not in DEFAULT_CATEGORIES:
                detectors.append((name, _label_pattern(name)))
        for item in tuple(designated_values or ()):
            if (
                isinstance(item, str)
                or not isinstance(item, Sequence)
                or len(item) != 2
            ):
                raise SensitivityCategoryError("designated values must be (category, value) pairs")
            category, value = item
            checked = _check_category(category)
            if not isinstance(value, str) or not value.strip():
                raise SensitivityCategoryError("designated values must be non-empty strings")
            if "\x00" in value:
                raise SensitivityCategoryError("designated values must not contain NUL")
            detectors.append((checked, _whole_token(value)))
        secrets: list[str] = []
        for secret in tuple(configured_secrets or ()):
            if not isinstance(secret, str) or not secret:
                raise SensitivityCategoryError("configured secrets must be non-empty strings")
            if "\x00" in secret:
                raise SensitivityCategoryError("configured secrets must not contain NUL")
            secrets.append(secret)
        self._categories: tuple[str, ...] = tuple(ordered)
        self._detectors: tuple[tuple[str, re.Pattern[str]], ...] = tuple(detectors)
        self._secrets: tuple[str, ...] = tuple(sorted(set(secrets), key=lambda item: (-len(item), item)))
        self._sink = trace_sink

    @property
    def categories(self) -> tuple[str, ...]:
        """The protected category names, defaults included, in stable order."""
        return self._categories

    @property
    def trace_sink(self):
        """Return the optional safe-event sink injected at construction."""
        return self._sink

    def assess(self, content: str) -> SensitivityDecision:
        """Classify ``content``; uncertainty is always the safe local route."""
        try:
            category, classification, redacted = self._classify(content)
            route_local = classification is not SensitivityClass.NORMAL
            decision = SensitivityDecision(
                classification,
                route_local,
                redacted,
                category,
            )
        except Exception:
            # Fail closed: an internal classification failure is treated as
            # unredactable sensitive content that must stay local.
            decision = SensitivityDecision(
                SensitivityClass.SENSITIVE,
                True,
                False,
                UNCLASSIFIED_CATEGORY,
            )
        self._emit(decision)
        return decision

    def redact(self, content: str) -> str:
        """Return ``content`` with sensitive spans replaced by typed placeholders.

        Every match becomes ``[redacted:<category>]``.  Existing placeholders
        are left untouched so redaction is idempotent.  Content that cannot be
        classified safely is replaced entirely by the fixed
        ``[redacted:sensitive]`` placeholder, so the return value never
        contains an unredacted sensitive value.
        """
        try:
            if not isinstance(content, str) or "\x00" in content:
                return UNREDACTABLE_PLACEHOLDER
            parts: list[str] = []
            last = 0
            for match in _PLACEHOLDER_SPAN_RE.finditer(content):
                parts.append(self._redact_segment(content[last:match.start()]))
                parts.append(match.group(0))
                last = match.end()
            parts.append(self._redact_segment(content[last:]))
            return "".join(parts)
        except Exception:
            # Redaction must never raise and never fall back to the input.
            return UNREDACTABLE_PLACEHOLDER

    def _redact_segment(self, segment: str) -> str:
        """Redact one placeholder-free segment in a single pass.

        Matches are collected against the original segment, so a placeholder
        inserted for one match can never be re-scanned or nested by a later
        detector.  The earliest match wins; ties prefer the longest match and
        then detector declaration order.
        """
        spans: list[tuple[int, int, int, str]] = []
        priority = 0
        for category, pattern in self._detectors:
            for match in pattern.finditer(segment):
                if match.end() > match.start():
                    spans.append((match.start(), match.end(), priority, category))
            priority += 1
        for secret in self._secrets:
            start = 0
            while True:
                index = segment.find(secret, start)
                if index < 0:
                    break
                spans.append(
                    (index, index + len(secret), priority, CREDENTIALS_CATEGORY)
                )
                start = index + max(1, len(secret))
            priority += 1
        if not spans:
            return segment
        spans.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2]))
        parts: list[str] = []
        cursor = 0
        for start, end, _priority, category in spans:
            if start < cursor:
                continue
            parts.append(segment[cursor:start])
            parts.append(_placeholder(category))
            cursor = end
        parts.append(segment[cursor:])
        return "".join(parts)

    def redact_value(self, value: object) -> object:
        """Recursively redact strings in JSON-like data (for safe traces)."""
        try:
            if isinstance(value, str):
                return self.redact(value)
            if isinstance(value, Mapping):
                return {
                    (self.redact(key) if isinstance(key, str) else key): self.redact_value(item)
                    for key, item in value.items()
                }
            if isinstance(value, Sequence) and not isinstance(
                value, (bytes, bytearray, memoryview)
            ):
                return [self.redact_value(item) for item in value]
            return value
        except Exception:
            return UNREDACTABLE_PLACEHOLDER

    # -- internals ---------------------------------------------------------

    def _classify(
        self, content: object
    ) -> tuple[str, SensitivityClass, bool]:
        # Fail closed: anything that cannot be classified safely is treated
        # as sensitive content that must stay local and cannot be redacted.
        if not isinstance(content, str) or "\x00" in content:
            return (UNCLASSIFIED_CATEGORY, SensitivityClass.SENSITIVE, False)
        try:
            # Existing typed placeholders are inert; they never trigger a new
            # decision and never get redacted a second time.
            visible = _PLACEHOLDER_SPAN_RE.sub(
                lambda match: " " * len(match.group(0)), content
            )
            for category, pattern in self._detectors:
                if pattern.search(visible):
                    classification = (
                        SensitivityClass.SECRET
                        if category in _SECRET_CATEGORIES
                        else SensitivityClass.SENSITIVE
                    )
                    return (category, classification, True)
            for secret in self._secrets:
                if secret in visible:
                    return (CREDENTIALS_CATEGORY, SensitivityClass.SECRET, True)
        except Exception:
            return (UNCLASSIFIED_CATEGORY, SensitivityClass.SENSITIVE, False)
        return ("", SensitivityClass.NORMAL, False)

    def _emit(self, decision: SensitivityDecision) -> None:
        if self._sink is None:
            return
        if not (decision.route_local or decision.redacted):
            return
        try:
            self._sink.emit(
                SensitivityTraceEvent(
                    decision.category or UNCLASSIFIED_CATEGORY,
                    ROUTE_LOCAL if decision.route_local else ROUTE_HOSTED,
                    decision.redacted,
                )
            )
        except Exception:
            # A trace failure must never weaken or break a privacy decision,
            # and the event carries no content to recover.
            return


__all__ = [
    "AUTHENTICATION_CATEGORY",
    "CREDENTIALS_CATEGORY",
    "DEFAULT_CATEGORIES",
    "PRIVATE_IDENTIFIERS_CATEGORY",
    "ROUTE_HOSTED",
    "ROUTE_LOCAL",
    "SENSITIVITY_DECISION_EVENT",
    "UNCLASSIFIED_CATEGORY",
    "UNREDACTABLE_PLACEHOLDER",
    "ConfiguredSensitivityGate",
    "SensitivityCategoryError",
    "SensitivityTraceEvent",
]

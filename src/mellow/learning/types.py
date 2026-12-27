"""Immutable M03 domain types and typed safe errors for the Self Model and Learning Engine.

The types here are deliberately minimal: they carry identifiers, version labels,
scores, bounded safe text, and lifecycle states.  They never carry conversation
text, secrets, or raw payloads.  Every dataclass is frozen; every factory
returns a ``Result`` so expected validation failures are values, not
exceptions.
"""

from __future__ import annotations

import json
import random
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import NewType

from mellow.shared.errors import MellowError

# ---------------------------------------------------------------------------
# Opaque identifiers (same construction pattern as mellow.shared.ids)
# ---------------------------------------------------------------------------

BuildId = NewType("BuildId", str)
FeedbackId = NewType("FeedbackId", str)
ChangeId = NewType("ChangeId", str)


def _new_hex(rng: random.Random | None) -> str:
    if rng is None:
        return uuid.uuid4().hex
    return f"{rng.getrandbits(128):032x}"


def new_build_id(rng: random.Random | None = None) -> BuildId:
    return BuildId(_new_hex(rng))


def new_feedback_id(rng: random.Random | None = None) -> FeedbackId:
    return FeedbackId(_new_hex(rng))


def new_change_id(rng: random.Random | None = None) -> ChangeId:
    return ChangeId(_new_hex(rng))


# ---------------------------------------------------------------------------
# Bounded safe-text rules
# ---------------------------------------------------------------------------

MAX_VERSION_LABEL_LENGTH = 64
MAX_COMMIT_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 200
MAX_REASON_LENGTH = 200
MAX_PAYLOAD_LENGTH = 500
MAX_TURN_REF_LENGTH = 120

_SAFE_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/+\-]*\Z")
_SAFE_COMMIT = re.compile(r"[0-9a-f]{6,40}\Z")
_SAFE_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,;:_()/+\-]*\Z")
_SAFE_TURN_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_=;./+\-]*\Z")

MAX_IDENTIFIER_LENGTH = 64
MAX_CODE_LENGTH = 64
MAX_SETTING_VALUE_TEXT = 32
MAX_HEX_ID_LENGTH = 64


def _require_safe_text(value: str, *, field: str, regex: re.Pattern[str], max_length: int) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    if not value or len(value) > max_length:
        raise ValueError(f"{field} must be 1..{max_length} characters")
    if regex.match(value) is None:
        raise ValueError(f"{field} contains unsafe characters")


def _require_hex_id(value: str, *, field: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    if not value or len(value) > MAX_HEX_ID_LENGTH or not re.fullmatch(r"[0-9a-f]+", value):
        raise ValueError(f"{field} must be an opaque hex identifier")


# ---------------------------------------------------------------------------
# Lifecycle states
# ---------------------------------------------------------------------------

class ChangeState(StrEnum):
    ACTIVE = "active"
    REVERTED = "reverted"


class FeedbackKind(StrEnum):
    CORRECTION = "correction"
    RATING = "rating"
    DISMISSAL = "dismissal"


# ---------------------------------------------------------------------------
# Builds and manifests
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Build:
    """One recorded version of the running Core Service."""

    build_id: BuildId
    version_label: str
    commit: str
    built_at: datetime | None  # injected by the caller (deterministic domain logic)

    def __post_init__(self) -> None:
        _require_hex_id(self.build_id, field="build_id")
        _require_safe_text(
            self.version_label, field="version_label", regex=_SAFE_TEXT, max_length=MAX_VERSION_LABEL_LENGTH
        )
        _require_safe_text(
            self.commit, field="commit", regex=_SAFE_COMMIT, max_length=MAX_COMMIT_LENGTH
        )
        if self.built_at is not None and self.built_at.tzinfo is None:
            raise ValueError("built_at must be timezone-aware or None")


@dataclass(frozen=True, slots=True)
class CapabilityEntry:
    """One capability entry inside a stored manifest."""

    name: str
    available: bool
    description: str

    def __post_init__(self) -> None:
        _require_safe_text(
            self.name, field="name", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH
        )
        _require_safe_text(
            self.description, field="description", regex=_SAFE_TEXT, max_length=MAX_DESCRIPTION_LENGTH
        )


def manifest_json_for(entries: dict[str, CapabilityEntry]) -> str:
    """Render a deterministic JSON document for a manifest's entries."""
    if not isinstance(entries, dict):
        raise TypeError("entries must be a dict")
    for key, value in entries.items():
        if not isinstance(value, CapabilityEntry):
            raise TypeError("entries values must be CapabilityEntry")
    payload = {
        name: {"available": entry.available, "description": entry.description}
        for name, entry in sorted(entries.items())
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def entries_from_manifest_json(document: str) -> dict[str, CapabilityEntry]:
    """Rebuild manifest entries from a stored JSON document."""
    if not isinstance(document, str):
        raise TypeError("document must be a string")
    if len(document) > 1_000_000:
        raise ValueError("document exceeds the manifest size bound")
    payload = json.loads(document)
    if not isinstance(payload, dict):
        raise ValueError("document must contain a JSON object")
    return {
        str(name): CapabilityEntry(name=str(name), available=bool(item["available"]), description=str(item["description"]))
        for name, item in sorted(payload.items())
    }


# ---------------------------------------------------------------------------
# Manifest diff
# ---------------------------------------------------------------------------

class DeltaDirection(StrEnum):
    ADDED = "added"
    CHANGED = "changed"
    REMOVED = "removed"


@dataclass(frozen=True, slots=True)
class CapabilityDelta:
    """One added/changed/removed entry between two builds' manifests."""

    direction: DeltaDirection
    name: str
    previous: CapabilityEntry | None
    current: CapabilityEntry | None

    def __post_init__(self) -> None:
        if not isinstance(self.direction, DeltaDirection):
            raise TypeError("direction must be a DeltaDirection")
        _require_safe_text(self.name, field="name", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        if self.direction is DeltaDirection.ADDED and self.previous is not None:
            raise ValueError("added deltas carry no previous entry")
        if self.direction is DeltaDirection.REMOVED and self.current is not None:
            raise ValueError("removed deltas carry no current entry")
        if self.direction is DeltaDirection.CHANGED and (self.previous is None or self.current is None):
            raise ValueError("changed deltas need both entries")


@dataclass(frozen=True, slots=True)
class ManifestDiff:
    """Deterministic comparison result of two builds' manifests."""

    deltas: tuple[CapabilityDelta, ...]

    @property
    def empty(self) -> bool:
        return not self.deltas

    def by_direction(self, direction: DeltaDirection) -> tuple[CapabilityDelta, ...]:
        return tuple(delta for delta in self.deltas if delta.direction is direction)


def diff_manifests(
    previous: dict[str, CapabilityEntry], current: dict[str, CapabilityEntry]
) -> ManifestDiff:
    """Return the exact added/changed/removed delta set between two manifests."""
    if not isinstance(previous, dict) or not isinstance(current, dict):
        raise TypeError("previous and current must be dicts of CapabilityEntry")
    deltas: list[CapabilityDelta] = []
    for name in sorted(set(previous) - set(current)):
        deltas.append(CapabilityDelta(DeltaDirection.REMOVED, name, previous[name], None))
    for name in sorted(set(current) - set(previous)):
        deltas.append(CapabilityDelta(DeltaDirection.ADDED, name, None, current[name]))
    for name in sorted(set(previous) & set(current)):
        before, after = previous[name], current[name]
        if (
            before.available != after.available
            or before.description != after.description
        ):
            deltas.append(CapabilityDelta(DeltaDirection.CHANGED, name, before, after))
    return ManifestDiff(tuple(deltas))


# ---------------------------------------------------------------------------
# Mellow record drafts (one per capability delta)
# ---------------------------------------------------------------------------

class MellowRecordKind(StrEnum):
    SELF_FACT = "self_fact"
    SELF_EPISODE = "self_episode"
    SELF_OPINION = "self_opinion"
    SELF_HABIT = "self_habit"


@dataclass(frozen=True, slots=True)
class MellowRecordDraft:
    """A Mellow-subject record to append through the existing MemoryService."""

    kind: MellowRecordKind
    content: str
    source_build_id: BuildId

    def __post_init__(self) -> None:
        if not isinstance(self.kind, MellowRecordKind):
            raise TypeError("kind must be a MellowRecordKind")
        _require_safe_text(self.content, field="content", regex=_SAFE_TEXT, max_length=MAX_REASON_LENGTH)
        _require_hex_id(self.source_build_id, field="source_build_id")


def mellow_records_for_diff(diff: ManifestDiff, build_id: BuildId) -> tuple[MellowRecordDraft, ...]:
    """One draft per delta; an empty diff produces no drafts."""
    if not isinstance(diff, ManifestDiff):
        raise TypeError("diff must be a ManifestDiff")
    drafts: list[MellowRecordDraft] = []
    for delta in diff.deltas:
        if delta.direction is DeltaDirection.ADDED:
            text = f"I gained the ability: {delta.name}"
        elif delta.direction is DeltaDirection.REMOVED:
            text = f"I lost the ability: {delta.name}"
        else:
            text = f"My ability changed: {delta.name}"
        drafts.append(MellowRecordDraft(MellowRecordKind.SELF_FACT, text, build_id))
    return tuple(drafts)


# ---------------------------------------------------------------------------
# Weakness awareness and life story
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class WeakGroup:
    """One Scenario group whose latest score is below its target."""

    group: str
    score: float
    target: float
    run_id: str
    built_at: datetime | None

    def __post_init__(self) -> None:
        _require_safe_text(self.group, field="group", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        for field in ("score", "target"):
            value = getattr(self, field)
            if not isinstance(value, float) or not 0.0 <= value <= 1.0:
                raise ValueError(f"{field} must be a float in [0, 1]")
        _require_safe_text(self.run_id, field="run_id", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        if self.built_at is not None and self.built_at.tzinfo is None:
            raise ValueError("built_at must be timezone-aware or None")


@dataclass(frozen=True, slots=True)
class LifeStoryView:
    """Safe structured history for 'how have you changed' answers."""

    builds: tuple[Build, ...]
    deltas: tuple[CapabilityDelta, ...]
    weak_groups: tuple[WeakGroup, ...]

    def __post_init__(self) -> None:
        for build in self.builds:
            if not isinstance(build, Build):
                raise TypeError("builds entries must be Build values")
        for delta in self.deltas:
            if not isinstance(delta, CapabilityDelta):
                raise TypeError("deltas entries must be CapabilityDelta values")
        for group in self.weak_groups:
            if not isinstance(group, WeakGroup):
                raise TypeError("weak_groups entries must be WeakGroup values")


# ---------------------------------------------------------------------------
# Feedback and learned changes
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Feedback:
    """One explicit Owner action on a past response or suggestion."""

    feedback_id: FeedbackId
    turn_ref: str
    kind: FeedbackKind
    payload: str
    created_at: datetime | None

    def __post_init__(self) -> None:
        _require_hex_id(self.feedback_id, field="feedback_id")
        _require_safe_text(
            self.turn_ref, field="turn_ref", regex=_SAFE_TURN_REF, max_length=MAX_TURN_REF_LENGTH
        )
        if not isinstance(self.kind, FeedbackKind):
            raise TypeError("kind must be a FeedbackKind")
        _require_safe_text(self.payload, field="payload", regex=_SAFE_TEXT, max_length=MAX_PAYLOAD_LENGTH)
        if self.created_at is not None and self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware or None")


@dataclass(frozen=True, slots=True)
class SettingKey:
    """A named, closed-set behavior setting a learned change may adjust."""

    value: str

    def __post_init__(self) -> None:
        _require_safe_text(self.value, field="value", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)

    def __hash__(self) -> int:
        return hash(self.value)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class SettingValue:
    """A bounded value for one setting key."""

    key: SettingKey
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.key, SettingKey):
            raise TypeError("key must be a SettingKey")
        _require_safe_text(self.text, field="text", regex=_SAFE_TEXT, max_length=MAX_SETTING_VALUE_TEXT)

    def __str__(self) -> str:
        return self.text


@dataclass(frozen=True, slots=True)
class LearnedChange:
    """One bounded, reversible adjustment derived from recorded feedback."""

    change_id: ChangeId
    target: SettingKey
    before: SettingValue
    after: SettingValue
    reason: str
    feedback_ids: tuple[FeedbackId, ...]
    state: ChangeState
    created_at: datetime | None
    reverted_at: datetime | None

    def __post_init__(self) -> None:
        _require_hex_id(self.change_id, field="change_id")
        if not isinstance(self.target, SettingKey):
            raise TypeError("target must be a SettingKey")
        if not isinstance(self.before, SettingValue) or not isinstance(self.after, SettingValue):
            raise TypeError("before and after must be SettingValue values")
        if self.before.key != self.target or self.after.key != self.target:
            raise ValueError("before/after keys must equal the target key")
        _require_safe_text(self.reason, field="reason", regex=_SAFE_TEXT, max_length=MAX_REASON_LENGTH)
        for feedback_id in self.feedback_ids:
            _require_hex_id(feedback_id, field="feedback_ids entries")
        if not isinstance(self.state, ChangeState):
            raise TypeError("state must be a ChangeState")
        if self.state is ChangeState.REVERTED and self.reverted_at is None:
            raise ValueError("reverted changes need reverted_at")
        if self.state is ChangeState.ACTIVE and self.reverted_at is not None:
            raise ValueError("active changes cannot carry reverted_at")
        for stamp in (self.created_at, self.reverted_at):
            if stamp is not None and stamp.tzinfo is None:
                raise ValueError("timestamps must be timezone-aware or None")


@dataclass(frozen=True, slots=True)
class ToolCallSummary:
    """One tool call and its result, as recorded in a trace."""

    tool: str
    call_id: str
    status: str
    error_code: str | None = None

    def __post_init__(self) -> None:
        _require_safe_text(self.tool, field="tool", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        _require_safe_text(self.call_id, field="call_id", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        _require_safe_text(self.status, field="status", regex=_SAFE_TEXT, max_length=MAX_CODE_LENGTH)
        if self.error_code is not None:
            _require_safe_text(self.error_code, field="error_code", regex=_SAFE_TEXT, max_length=MAX_CODE_LENGTH)


@dataclass(frozen=True, slots=True)
class ContextSummary:
    """Safe shape-only context accounting from a stored trace."""

    messages: int
    tools_offered: tuple[str, ...]
    approx_tokens: int | None
    budget_tokens: int | None

    def __post_init__(self) -> None:
        if not isinstance(self.messages, int) or isinstance(self.messages, bool) or self.messages < 0:
            raise ValueError("messages must be a non-negative int")
        for name in self.tools_offered:
            _require_safe_text(name, field="tools_offered entry", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        if self.approx_tokens is not None and (
            not isinstance(self.approx_tokens, int) or isinstance(self.approx_tokens, bool) or self.approx_tokens < 0
        ):
            raise ValueError("approx_tokens must be a non-negative int or None")
        if self.budget_tokens is not None and (
            not isinstance(self.budget_tokens, int) or isinstance(self.budget_tokens, bool) or self.budget_tokens < 0
        ):
            raise ValueError("budget_tokens must be a non-negative int or None")


@dataclass(frozen=True, slots=True)
class UsageSummary:
    """Token usage recorded by a model call event."""

    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None

    def __post_init__(self) -> None:
        for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = getattr(self, field)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
                raise ValueError(f"{field} must be a non-negative int or None")


@dataclass(frozen=True, slots=True)
class SensitivitySummary:
    """One sensitivity decision recorded by a trace."""

    category: str
    route: str
    redacted: bool

    def __post_init__(self) -> None:
        _require_safe_text(self.category, field="category", regex=_SAFE_TEXT, max_length=MAX_CODE_LENGTH)
        _require_safe_text(self.route, field="route", regex=_SAFE_TEXT, max_length=MAX_CODE_LENGTH)


@dataclass(frozen=True, slots=True)
class SelfExplanation:
    """Safe, shape-only reconstruction of why a past reply was produced.

    Contains only identifiers, counts, codes, and durations from the stored
    trace — never conversation text or secrets (Decision 0007).
    """

    trace_id: str
    trace_unavailable: bool
    model_used: str | None
    finish_reason: str | None
    tool_calls: tuple[ToolCallSummary, ...]
    context: ContextSummary
    usage: UsageSummary
    sensitivity: tuple[SensitivitySummary, ...]

    def __post_init__(self) -> None:
        if self.trace_unavailable:
            if self.trace_id and len(self.trace_id) > MAX_IDENTIFIER_LENGTH:
                raise ValueError("trace_id exceeds the length bound")
        else:
            _require_safe_text(self.trace_id, field="trace_id", regex=_SAFE_IDENTIFIER, max_length=MAX_IDENTIFIER_LENGTH)
        if not isinstance(self.trace_unavailable, bool):
            raise TypeError("trace_unavailable must be a bool")
        if self.model_used is not None:
            _require_safe_text(self.model_used, field="model_used", regex=_SAFE_TEXT, max_length=MAX_REASON_LENGTH)
        if self.finish_reason is not None:
            _require_safe_text(self.finish_reason, field="finish_reason", regex=_SAFE_TEXT, max_length=MAX_CODE_LENGTH)
        for call in self.tool_calls:
            if not isinstance(call, ToolCallSummary):
                raise TypeError("tool_calls entries must be ToolCallSummary values")
        if not isinstance(self.context, ContextSummary):
            raise TypeError("context must be a ContextSummary")
        if not isinstance(self.usage, UsageSummary):
            raise TypeError("usage must be a UsageSummary")
        for decision in self.sensitivity:
            if not isinstance(decision, SensitivitySummary):
                raise TypeError("sensitivity entries must be SensitivitySummary values")


UTC = UTC  # re-exported convenience for callers building values inline

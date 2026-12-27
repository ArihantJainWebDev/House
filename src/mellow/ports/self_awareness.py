"""Injected ports for M03 self-awareness operations.

Only domain values and standard-library boundary types appear here.  Concrete
SQLite stores, model clients, filesystems, and network clients are adapters
selected by bootstrap.  The ports reuse the existing M01 Trace, Clock, Memory,
Retrieval, and Tool ports where those milestones already define them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from mellow.learning.errors import LearningFailure
from mellow.shared.types import Result
from mellow.learning.types import (
    Build,
    BuildId,
    Feedback,
    FeedbackId,
    LearnedChange,
    ChangeId,
    SettingKey,
    SettingValue,
)


@dataclass(frozen=True, slots=True)
class ManifestDocument:
    """Safe wrapper for one stored manifest JSON document."""

    build_id: BuildId
    document: str


class BuildStore(Protocol):
    """Append and read builds and their manifests (M03 Requirement 2)."""

    def append_build(
        self, build: Build, manifest_document: str
    ) -> Result[BuildId, LearningFailure]: ...

    def latest_build(self) -> Result[Build | None, LearningFailure]: ...

    def manifest_for(self, build_id: BuildId) -> Result[str | None, LearningFailure]: ...

    def builds_since(self, since: datetime) -> Result[Sequence[Build], LearningFailure]: ...


class EvaluationHistoryStore(Protocol):
    """Read-only view over stored evaluation runs (M03 Requirement 3)."""

    def latest_run_id(self) -> Result[str | None, LearningFailure]: ...

    def group_results(self, run_id: str) -> Result[Sequence[tuple[str, float, float]], LearningFailure]: ...

    def runs_since(self, since: datetime) -> Result[Sequence[str], LearningFailure]: ...


class FeedbackStore(Protocol):
    """Append and read recorded Owner feedback (M03 Requirement 5.1)."""

    def append(self, feedback: Feedback) -> Result[FeedbackId, LearningFailure]: ...

    def get(self, feedback_id: FeedbackId) -> Result[Feedback | None, LearningFailure]: ...

    def for_turn(self, turn_ref: str) -> Result[Sequence[Feedback], LearningFailure]: ...


class LearnedChangeStore(Protocol):
    """Append and read learned changes with their lifecycle state."""

    def append(self, change: LearnedChange) -> Result[ChangeId, LearningFailure]: ...

    def active(self) -> Result[Sequence[LearnedChange], LearningFailure]: ...

    def mark_reverted(
        self, change_id: ChangeId, reverted_at: datetime
    ) -> Result[LearnedChange, LearningFailure]: ...

    def history(self) -> Result[Sequence[LearnedChange], LearningFailure]: ...


class BehaviorSettings(Protocol):
    """The bounded, named settings a learned change may adjust."""

    def current(self, key: SettingKey) -> Result[SettingValue, LearningFailure]: ...

    def apply(self, key: SettingKey, value: SettingValue) -> Result[SettingValue, LearningFailure]: ...

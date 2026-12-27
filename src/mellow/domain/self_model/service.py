"""M03 Self Model service: build history, manifest diffs, and the life story view.

Builds on the existing m01 manifest module and the M03 Build Store port.  All
methods degrade gracefully: store failures return an empty or partial view
rather than raising, so the Self Model never blocks a reply.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Sequence

from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.types import (
    Build,
    BuildId,
    CapabilityDelta,
    CapabilityEntry,
    LifeStoryView,
    WeakGroup,
    diff_manifests,
    entries_from_manifest_json,
)
from mellow.ports.self_awareness import BuildStore, EvaluationHistoryStore
from mellow.shared.types import Err, Ok, Result


class SelfModelService:
    """View over build history and capability changes.

    Wraps a ``BuildStore`` and an optional ``EvaluationHistoryStore`` to
    assemble the life story view used by "how have you changed" answers.
    All methods degrade gracefully: store failures return an empty or partial
    view rather than raising, so the Self Model never blocks a reply.
    """

    def __init__(
        self,
        build_store: BuildStore,
        evaluation_history_store: EvaluationHistoryStore | None = None,
    ) -> None:
        self._build_store = build_store
        self._eval_history = evaluation_history_store

    def record_build(
        self, build: Build, manifest_document: str
    ) -> Result[BuildId, Exception]:
        """Record one build and its manifest.  Degrades on store errors."""
        try:
            return self._build_store.append_build(build, manifest_document)
        except Exception:  # noqa: BLE001 - degrade, never block a reply
            return Err(LearningFailure(FailureCode.STORAGE))

    def life_story(
        self, since: datetime | None = None
    ) -> Result[LifeStoryView, Exception]:
        """Builds, capability deltas, and weakness data over a time window.

        When ``since`` is ``None``, returns all stored history.  Degrades to
        an empty view on store errors.
        """
        try:
            if since is None:
                since = datetime(1, 1, 1, tzinfo=UTC)
            builds_result = self._build_store.builds_since(since)
            if isinstance(builds_result, Err):
                return Ok(LifeStoryView(builds=(), deltas=(), weak_groups=()))
            builds = builds_result.value

            deltas: list[CapabilityDelta] = []
            previous_entries: dict[str, CapabilityEntry] = {}
            for build in builds:
                manifest_result = self._build_store.manifest_for(build.build_id)
                entries: dict[str, CapabilityEntry] = {}
                if isinstance(manifest_result, Ok) and manifest_result.value is not None:
                    entries = entries_from_manifest_json(manifest_result.value)
                if previous_entries:
                    diff = diff_manifests(previous_entries, entries)
                    deltas.extend(diff.deltas)
                previous_entries = entries

            # Evaluation-aware weakness data is wired at CP3; CP1 returns an
            # empty weak-group set so the life story view is complete without it.
            weak_groups: tuple[WeakGroup, ...] = ()

            return Ok(
                LifeStoryView(
                    builds=tuple(builds),
                    deltas=tuple(deltas),
                    weak_groups=weak_groups,
                )
            )
        except Exception:  # noqa: BLE001 - degrade, never block a reply
            return Ok(LifeStoryView(builds=(), deltas=(), weak_groups=()))

    def weak_groups(self) -> Result[tuple[WeakGroup, ...], Exception]:
        """Scenario groups whose latest score is below their target.

        Degrades to an empty tuple when evaluation history is unavailable.
        """
        if self._eval_history is None:
            return Ok(())
        try:
            result = self._eval_history.group_results("")
            if isinstance(result, Err):
                return Ok(())
            return Ok(
                tuple(
                    WeakGroup(
                        group=name,
                        score=score,
                        target=target,
                        run_id="",
                        built_at=None,
                    )
                    for name, score, target in result.value
                    if score < target
                )
            )
        except Exception:  # noqa: BLE001 - degrade
            return Ok(())

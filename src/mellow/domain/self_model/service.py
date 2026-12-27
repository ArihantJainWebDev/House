"""M03 Self Model service: build history, manifest diffs, life story, self-explanation, and weakness awareness.

Builds on the existing m01 manifest module and the M03 Build Store port.  All
methods degrade gracefully: store failures return an empty or partial view
rather than raising, so the Self Model never blocks a reply.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Sequence

from mellow.domain.trace.events import EventKind, TraceEvent
from mellow.domain.trace.replay import replay_trace
from mellow.domain.trace.store import TraceStore
from mellow.learning.errors import FailureCode, LearningFailure
from mellow.learning.types import (
    Build,
    BuildId,
    CapabilityDelta,
    CapabilityEntry,
    ContextSummary,
    LifeStoryView,
    SensitivitySummary,
    SelfExplanation,
    ToolCallSummary,
    UsageSummary,
    WeakGroup,
    diff_manifests,
    entries_from_manifest_json,
)
from mellow.ports.self_awareness import BuildStore, EvaluationHistoryStore
from mellow.shared.ids import TraceId
from mellow.shared.types import Err, Ok, Result

_EXPLAIN_MAX_TOOL_CALLS = 50
"""Cap on tool calls reported in one explanation view."""


class SelfModelService:
    """View over build history, capability changes, recorded traces, and evaluation weakness.

    Wraps a ``BuildStore``, an optional ``EvaluationHistoryStore``, and an
    optional ``TraceStore`` to assemble the life story view and to answer
    "why did you say that" from a stored trace.
    All methods degrade gracefully: store failures return an empty or partial
    view rather than raising, so the Self Model never blocks a reply.
    """

    def __init__(
        self,
        build_store: BuildStore,
        evaluation_history_store: EvaluationHistoryStore | None = None,
        trace_store: TraceStore | None = None,
    ) -> None:
        self._build_store = build_store
        self._eval_history = evaluation_history_store
        self._trace_store = trace_store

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

            weak_groups: tuple[WeakGroup, ...] = ()
            weak_result = self.weak_groups()
            if isinstance(weak_result, Ok):
                weak_groups = weak_result.value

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

        Reads the latest evaluation run and compares each group's score with
        its stored baseline.  Degrades to an empty tuple when evaluation
        history is unavailable.
        """
        if self._eval_history is None:
            return Ok(())
        try:
            latest_result = self._eval_history.latest_run_id()
            if isinstance(latest_result, Err) or latest_result.value is None:
                return Ok(())
            run_id = latest_result.value
            groups_result = self._eval_history.group_results(run_id)
            if isinstance(groups_result, Err):
                return Ok(())
            weak: list[WeakGroup] = []
            for group_name, score, baseline in groups_result.value:
                if score < baseline:
                    weak.append(
                        WeakGroup(
                            group=group_name,
                            score=score,
                            target=baseline,
                            run_id=run_id,
                            built_at=None,
                        )
                    )
            return Ok(tuple(weak))
        except Exception:  # noqa: BLE001 - degrade
            return Ok(())

    def weakness_disclosure(self) -> Result[tuple[WeakGroup, ...], Exception]:
        """Weakness data formatted for reply-context injection.

        Identical to :meth:`weak_groups` but named for the context-assembler
        caller.  Degrades to an empty tuple when evaluation history is
        unavailable.
        """
        return self.weak_groups()

    def explain(self, trace_id: str | None = None) -> Result[SelfExplanation, Exception]:
        """Reconstruct why a past reply was produced, from its stored trace.

        ``trace_id`` may be ``None`` to explain the latest stored trace.
        Returns ``trace_unavailable=True`` when no trace exists for the
        reference, so the caller can state the limit honestly instead of
        guessing.  Only shape data (counts, codes, durations, identifiers) is
        included -- never conversation text or secrets.
        """
        try:
            resolved = trace_id
            if resolved is None:
                if self._trace_store is None:
                    return Ok(
                        SelfExplanation(
                            trace_id="",
                            trace_unavailable=True,
                            model_used=None,
                            finish_reason=None,
                            tool_calls=(),
                            context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
                            usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
                            sensitivity=(),
                        )
                    )
                latest = self._trace_store.list_traces(limit=1)
                if isinstance(latest, Err) or not latest.value:
                    return Ok(
                        SelfExplanation(
                            trace_id="",
                            trace_unavailable=True,
                            model_used=None,
                            finish_reason=None,
                            tool_calls=(),
                            context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
                            usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
                            sensitivity=(),
                        )
                    )
                resolved = str(latest.value[0].trace_id)

            _require_safe_trace_id(resolved)
            replay_result = replay_trace(self._trace_store, TraceId(resolved))
            if isinstance(replay_result, Err):
                # TraceNotFound or any store error => cannot reconstruct.
                return Ok(
                    SelfExplanation(
                        trace_id=resolved,
                        trace_unavailable=True,
                        model_used=None,
                        finish_reason=None,
                        tool_calls=(),
                        context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
                        usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
                        sensitivity=(),
                    )
                )

            return Ok(_build_explanation(resolved, replay_result.value))
        except Exception:  # noqa: BLE001 - degrade, never block a reply
            return Ok(
                SelfExplanation(
                    trace_id=trace_id or "",
                    trace_unavailable=True,
                    model_used=None,
                    finish_reason=None,
                    tool_calls=(),
                    context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
                    usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
                    sensitivity=(),
                )
            )


def _require_safe_trace_id(value: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError("trace_id must be non-empty")
    if len(value) > 128:
        raise ValueError("trace_id exceeds the length bound")


def _build_explanation(trace_id: str, replay) -> SelfExplanation:
    """Assemble a :class:`SelfExplanation` from a replayed trace."""
    model_used: str | None = None
    # An empty trace (no events) cannot explain anything.
    if not replay.events:
        return SelfExplanation(
            trace_id=trace_id,
            trace_unavailable=True,
            model_used=None,
            finish_reason=None,
            tool_calls=(),
            context=ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None),
            usage=UsageSummary(prompt_tokens=None, completion_tokens=None, total_tokens=None),
            sensitivity=(),
        )
    finish_reason: str | None = None
    tool_calls: list[ToolCallSummary] = []
    pending_results: dict[str, dict] = {}
    context = ContextSummary(messages=0, tools_offered=(), approx_tokens=None, budget_tokens=None)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    sensitivity: list[SensitivitySummary] = []

    for event in replay.events:
        kind = event.kind
        data = event.data
        if kind is EventKind.MODEL_CALL:
            provider = data.get("provider")
            model = data.get("model")
            if isinstance(provider, str) and isinstance(model, str):
                model_used = f"{provider}/{model}"
            finish_reason = data.get("finish_reason") if isinstance(data.get("finish_reason"), str) else None
            for field, target in (("prompt_tokens", "prompt"), ("completion_tokens", "completion"), ("total_tokens", "total")):
                value = data.get(field)
                if isinstance(value, int) and not isinstance(value, bool):
                    if target == "prompt":
                        prompt_tokens = value
                    elif target == "completion":
                        completion_tokens = value
                    else:
                        total_tokens = value
        elif kind is EventKind.TOOL_INVOKED:
            call_id = data.get("call_id")
            tool = data.get("tool")
            if isinstance(call_id, str) and isinstance(tool, str):
                pending_results[call_id] = {"tool": tool, "call_id": call_id}
        elif kind is EventKind.TOOL_RESULT:
            call_id = data.get("call_id")
            if isinstance(call_id, str) and call_id in pending_results:
                entry = pending_results.pop(call_id)
                tool_calls.append(
                    ToolCallSummary(
                        tool=entry["tool"],
                        call_id=call_id,
                        status=str(data.get("status", "unknown")),
                        error_code=data.get("error_code")
                        if isinstance(data.get("error_code"), str)
                        else None,
                    )
                )
        elif kind is EventKind.CONTEXT_ASSEMBLED:
            messages = data.get("messages")
            tools_offered = data.get("tools_offered")
            approx_tokens = data.get("approx_tokens")
            budget_tokens = data.get("budget_tokens")
            context = ContextSummary(
                messages=messages if isinstance(messages, int) and not isinstance(messages, bool) else 0,
                tools_offered=tuple(tools_offered)
                if isinstance(tools_offered, (list, tuple))
                and all(isinstance(item, str) for item in tools_offered)
                else (),
                approx_tokens=approx_tokens
                if isinstance(approx_tokens, int) and not isinstance(approx_tokens, bool)
                else None,
                budget_tokens=budget_tokens
                if isinstance(budget_tokens, int) and not isinstance(budget_tokens, bool)
                else None,
            )
        elif kind is EventKind.MEMORY_SENSITIVITY:
            category = data.get("category")
            route = data.get("route")
            redacted = data.get("redacted")
            if isinstance(category, str) and isinstance(route, str) and isinstance(redacted, bool):
                sensitivity.append(SensitivitySummary(category=category, route=route, redacted=redacted))

    # Any tool calls without a matching result are still reported (status unknown).
    for call_id, entry in pending_results.items():
        tool_calls.append(
            ToolCallSummary(tool=entry["tool"], call_id=call_id, status="unknown", error_code=None)
        )

    tool_calls = tool_calls[:_EXPLAIN_MAX_TOOL_CALLS]
    return SelfExplanation(
        trace_id=trace_id,
        trace_unavailable=False,
        model_used=model_used,
        finish_reason=finish_reason,
        tool_calls=tuple(tool_calls),
        context=context,
        usage=UsageSummary(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        ),
        sensitivity=tuple(sensitivity),
    )

"""Deterministic assembly of one model request's bounded context.

The assembler has no model, clock, memory store, or registry side effects.  It
only combines the caller-provided manifest, time snapshot, in-process turns,
and current message into a :class:`ModelRequest`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import ceil

from mellow.domain.self_model.manifest import CapabilityManifest
from mellow.domain.time_context import TimeContext
from mellow.learning.types import SelfExplanation, WeakGroup
from mellow.memory.types import LifecycleState, MemoryHit, ProfileProjection, SensitivityClass
from mellow.profile.projector import SafeProfileSummary
from mellow.ports.chat_model import Message, ModelRequest, ModelTask, ToolSpec
from mellow.shared.errors import ValidationError
from mellow.shared.types import Err, Ok, Result

MESSAGE_OVERHEAD = 4
TOOL_CALL_OVERHEAD = 8
TOOL_SPEC_OVERHEAD = 4

SERVICE_STATUS_CODES = frozenset({"reduced_capability"})
"""Closed set of service status codes allowed in the system context.

``reduced_capability`` is the requirement 8.4 status: only Local Models are
available, so the model must tell the Owner that capabilities are reduced.
The code is a fixed token, never free-form status text."""


def _json_value(value: object) -> object:
    """Convert immutable JSON containers used by domain values to JSON values."""
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _text_tokens(text: str) -> int:
    return max(1, ceil(len(text.encode("utf-8")) / 4))


def estimate_message_tokens(message: Message) -> int:
    """Return a deterministic conservative estimate for one model message."""
    if not isinstance(message, Message):
        raise ValidationError("message must be a Message", code="context_invalid_message")
    total = MESSAGE_OVERHEAD + _text_tokens(message.content)
    if message.tool_call_id is not None:
        total += _text_tokens(message.tool_call_id)
    if message.name is not None:
        total += _text_tokens(message.name)
    for call in message.tool_calls:
        total += TOOL_CALL_OVERHEAD + _text_tokens(call.call_id) + _text_tokens(call.name)
        total += _text_tokens(call.arguments)
    return total


def estimate_manifest_tokens(manifest: CapabilityManifest) -> int:
    """Return the estimate for the bounded manifest JSON in the system prompt."""
    if not isinstance(manifest, CapabilityManifest):
        raise ValidationError("manifest must be a CapabilityManifest", code="context_invalid_manifest")
    payload = {
        "schema_version": manifest.schema_version,
        "capabilities": [
            {
                "id": entry.id,
                "description": entry.description,
                "permission": entry.permission.value,
                "availability": entry.availability.value,
                "reason": entry.reason,
                "schema": _json_value(entry.schema),
            }
            for entry in manifest.capabilities
        ],
    }
    return _text_tokens(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _profile_entry(profile: SafeProfileSummary | ProfileProjection) -> dict[str, object]:
    if isinstance(profile, SafeProfileSummary):
        return {
            "field": profile.field_name,
            "summary": profile.summary,
            "supporting_record_ids": [str(item) for item in profile.supporting_record_ids],
        }
    if isinstance(profile, ProfileProjection):
        return {
            "field": profile.field_name,
            "summary": f"{profile.field_name}: supported by {len(profile.supporting_record_ids)} Owner record(s)",
            "supporting_record_ids": [str(item) for item in profile.supporting_record_ids],
        }
    raise ValidationError("profile contains an invalid value", code="context_invalid_profile")


def _memory_entry(hit: MemoryHit) -> dict[str, object]:
    if not isinstance(hit, MemoryHit):
        raise ValidationError("memory context contains an invalid value", code="context_invalid_memory")
    if hit.lifecycle is LifecycleState.FORGOTTEN or hit.sensitivity is not SensitivityClass.NORMAL:
        raise ValidationError("memory context contains ineligible data", code="context_ineligible_memory")
    return {
        "record_id": str(hit.record_id),
        "version_id": str(hit.version_id),
        "source_id": str(hit.source_id),
        "subject": hit.subject_key,
        "kind": hit.record_kind,
        "relevance": hit.relevance_score,
        "created_at": hit.created_at.isoformat(),
        "summary": hit.safe_summary,
    }


def _serialize_system(
    persona: str,
    manifest: CapabilityManifest,
    time_context: TimeContext,
    profile: Sequence[SafeProfileSummary | ProfileProjection],
    memories: Sequence[MemoryHit],
    service_status: str | None = None,
    self_explanation: SelfExplanation | None = None,
    weakness_disclosure: Sequence[WeakGroup] | None = None,
) -> str:
    elapsed: float | None
    if time_context.elapsed_since_previous is None:
        elapsed = None
    else:
        elapsed = time_context.elapsed_since_previous.total_seconds()
    payload = {
        "persona": persona,
        "profile": [_profile_entry(item) for item in profile],
        "retrieved_memory": [_memory_entry(item) for item in memories],
        "capability_manifest": {
            "schema_version": manifest.schema_version,
            "capabilities": [
                {
                    "id": entry.id,
                    "description": entry.description,
                    "permission": entry.permission.value,
                    "availability": entry.availability.value,
                    "reason": entry.reason,
                    "schema": _json_value(entry.schema),
                }
                for entry in manifest.capabilities
            ],
        },
        "time_context": {
            "date": time_context.local_date,
            "local_time": time_context.local_time,
            "timezone": time_context.timezone_name,
            "time_of_day": time_context.time_of_day,
            "elapsed_seconds": elapsed,
        },
    }
    if service_status is not None:
        # Fixed code from the closed set above, so the system prompt gains a
        # status section without admitting free-form status text.
        payload["service_status"] = service_status
    if self_explanation is not None:
        # Shape-only explanation data: no conversation text or secrets enter
        # the model prompt (Decision 0007).
        explanation_payload: dict[str, object] = {
            "trace_id": self_explanation.trace_id,
            "trace_unavailable": self_explanation.trace_unavailable,
        }
        if not self_explanation.trace_unavailable:
            explanation_payload["model_used"] = self_explanation.model_used
            explanation_payload["finish_reason"] = self_explanation.finish_reason
            explanation_payload["tool_calls"] = [
                {
                    "tool": call.tool,
                    "call_id": call.call_id,
                    "status": call.status,
                    "error_code": call.error_code,
                }
                for call in self_explanation.tool_calls
            ]
            explanation_payload["context"] = {
                "messages": self_explanation.context.messages,
                "tools_offered": list(self_explanation.context.tools_offered),
                "approx_tokens": self_explanation.context.approx_tokens,
                "budget_tokens": self_explanation.context.budget_tokens,
            }
            explanation_payload["usage"] = {
                "prompt_tokens": self_explanation.usage.prompt_tokens,
                "completion_tokens": self_explanation.usage.completion_tokens,
                "total_tokens": self_explanation.usage.total_tokens,
            }
            if self_explanation.sensitivity:
                explanation_payload["sensitivity_decisions"] = [
                    {"category": d.category, "route": d.route, "redacted": d.redacted}
                    for d in self_explanation.sensitivity
                ]
        payload["self_explanation"] = explanation_payload
    if weakness_disclosure:
        # Shape-only weakness data: group names, scores, and targets.  No
        # conversation text or secrets enter the model prompt (Decision 0007).
        payload["weakness_disclosure"] = [
            {
                "group": weak.group,
                "score": round(weak.score, 3),
                "target": round(weak.target, 3),
            }
            for weak in weakness_disclosure
        ]
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _estimate_tools(tools: Sequence[ToolSpec]) -> int:
    total = 0
    for tool in tools:
        encoded = json.dumps(
            {"name": tool.name, "description": tool.description, "parameters": _json_value(tool.parameters)},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        total += TOOL_SPEC_OVERHEAD + _text_tokens(encoded)
    return total


@dataclass(frozen=True, slots=True)
class ContextDiagnostics:
    """Content-free accounting for one bounded context assembly.

    Diagnostics intentionally contain only counts and token totals.  They can
    be copied into a trace event without exposing profile values, turn text,
    memory summaries, or identifiers.
    """

    budget_tokens: int
    estimated_tokens: int
    retained_profile: int
    retained_turns: int
    retained_memories: int
    omitted_turns: int
    omitted_memories: int
    reduced_context: bool

    def as_dict(self) -> dict[str, int | bool]:
        """Return a safe, content-free representation for observability."""
        return {
            "budget_tokens": self.budget_tokens,
            "estimated_tokens": self.estimated_tokens,
            "retained_profile": self.retained_profile,
            "retained_turns": self.retained_turns,
            "retained_memories": self.retained_memories,
            "omitted_turns": self.omitted_turns,
            "omitted_memories": self.omitted_memories,
            "reduced_context": self.reduced_context,
        }


@dataclass(frozen=True, slots=True)
class AssembledContext:
    """A request plus safe accounting needed by the later trace stage."""

    request: ModelRequest
    estimated_tokens: int
    omitted_turns: int
    omitted_memories: int = 0
    reduced_context: bool = False
    diagnostics: ContextDiagnostics | None = None
    manifest_included: bool = True


class ContextAssembler:
    """Build bounded requests from explicitly supplied, in-process context."""

    def __init__(self, persona: str, token_budget: int) -> None:
        if not isinstance(persona, str) or not persona.strip():
            raise ValidationError("persona must be non-empty", code="context_invalid_persona")
        if not isinstance(token_budget, int) or isinstance(token_budget, bool) or token_budget < 1:
            raise ValidationError("token budget must be positive", code="context_invalid_budget")
        self._persona = persona
        self._token_budget = token_budget

    @property
    def token_budget(self) -> int:
        return self._token_budget

    def assemble(
        self,
        *,
        manifest: CapabilityManifest,
        time_context: TimeContext,
        recent_turns: Iterable[Message],
        current_message: Message,
        profile: Iterable[SafeProfileSummary | ProfileProjection] = (),
        memories: Iterable[MemoryHit] = (),
        tools: Iterable[ToolSpec] = (),
        task: ModelTask = ModelTask.CHAT,
        reduced_capability: bool = False,
        self_explanation: SelfExplanation | None = None,
        weakness_disclosure: Sequence[WeakGroup] | None = None,
    ) -> Result[AssembledContext, ValidationError]:
        """Assemble a request, retaining the newest prior turns that fit.

        ``reduced_capability`` adds the fixed ``reduced_capability`` service
        status to the system prompt (requirement 8.4) so the model tells the
        Owner that only Local Models are available.
        """
        try:
            if not isinstance(reduced_capability, bool):
                raise ValidationError("reduced capability flag is invalid", code="context_invalid_input")
            service_status = "reduced_capability" if reduced_capability else None
            if not isinstance(manifest, CapabilityManifest):
                raise ValidationError("manifest must be a CapabilityManifest", code="context_invalid_manifest")
            if not isinstance(time_context, TimeContext):
                raise ValidationError("time context is invalid", code="context_invalid_time")
            if not isinstance(current_message, Message) or current_message.role != "user":
                raise ValidationError("current message must be a user Message", code="context_invalid_current")
            if not isinstance(task, ModelTask):
                task = ModelTask(task)
            prior = tuple(recent_turns)
            if any(not isinstance(message, Message) for message in prior):
                raise ValidationError("recent turns must contain Message values", code="context_invalid_turns")
            profile_items = tuple(profile)
            if any(not isinstance(item, (SafeProfileSummary, ProfileProjection)) for item in profile_items):
                raise ValidationError("profile must contain safe projection values", code="context_invalid_profile")
            memory_items = tuple(memories)
            if any(not isinstance(item, MemoryHit) for item in memory_items):
                raise ValidationError("memories must contain MemoryHit values", code="context_invalid_memory")
            eligible_memories = tuple(
                item
                for item in memory_items
                if item.lifecycle is not LifecycleState.FORGOTTEN
                and item.sensitivity is SensitivityClass.NORMAL
            )
            available_tools = tuple(tools)
            if any(not isinstance(tool, ToolSpec) for tool in available_tools):
                raise ValidationError("tools must contain ToolSpec values", code="context_invalid_tools")
            ordered_tools = tuple(sorted(available_tools, key=lambda tool: tool.name))
            ordered_memories = tuple(
                sorted(
                    eligible_memories,
                    # Relevance is the primary selector priority.  Recency is
                    # the deterministic tie-breaker before opaque IDs.
                    key=lambda item: (
                        -item.relevance_score,
                        -item.created_at.timestamp(),
                        str(item.record_id),
                        str(item.version_id),
                    ),
                )
            )
            base_system = Message("system", _serialize_system(self._persona, manifest, time_context, profile_items, (), service_status, self_explanation=self_explanation, weakness_disclosure=weakness_disclosure))
            current_cost = estimate_message_tokens(current_message)
            tools_cost = _estimate_tools(ordered_tools)
            fixed_cost = estimate_message_tokens(base_system) + current_cost + tools_cost
            if fixed_cost > self._token_budget:
                raise ValidationError(
                    "system and current message exceed token budget", code="context_budget_exceeded"
                )

            # Memory is selected before historical turns so a long session
            # cannot evict the highest-value retrieved records.  Each proposed
            # system prompt is re-estimated because memory summaries contribute
            # to the serialized system message size.
            selected_memories: list[MemoryHit] = []
            for candidate in ordered_memories:
                proposed = tuple((*selected_memories, candidate))
                proposed_system = Message(
                    "system", _serialize_system(self._persona, manifest, time_context, profile_items, proposed, service_status, self_explanation=self_explanation, weakness_disclosure=weakness_disclosure)
                )
                proposed_cost = estimate_message_tokens(proposed_system) + current_cost + tools_cost
                if proposed_cost <= self._token_budget:
                    selected_memories.append(candidate)

            system = Message(
                "system",
                _serialize_system(self._persona, manifest, time_context, profile_items, tuple(selected_memories), service_status, self_explanation=self_explanation, weakness_disclosure=weakness_disclosure),
            )
            remaining = self._token_budget - estimate_message_tokens(system) - current_cost - tools_cost
            kept_reversed: list[Message] = []
            for message in reversed(prior):
                cost = estimate_message_tokens(message)
                if cost <= remaining:
                    kept_reversed.append(message)
                    remaining -= cost
            kept = tuple(reversed(kept_reversed))
            messages = (system, *kept, current_message)
            estimated = sum(estimate_message_tokens(message) for message in messages) + tools_cost
            if estimated > self._token_budget:
                raise ValidationError("context exceeds token budget", code="context_budget_exceeded")

            omitted_turns = len(prior) - len(kept)
            omitted_memories = len(memory_items) - len(selected_memories)
            diagnostics = ContextDiagnostics(
                budget_tokens=self._token_budget,
                estimated_tokens=estimated,
                retained_profile=len(profile_items),
                retained_turns=len(kept),
                retained_memories=len(selected_memories),
                omitted_turns=omitted_turns,
                omitted_memories=omitted_memories,
                reduced_context=bool(omitted_turns or omitted_memories),
            )
            return Ok(
                AssembledContext(
                    request=ModelRequest(task=task, messages=messages, tools=ordered_tools),
                    estimated_tokens=estimated,
                    omitted_turns=omitted_turns,
                    omitted_memories=omitted_memories,
                    reduced_context=diagnostics.reduced_context,
                    diagnostics=diagnostics,
                )
            )
        except (TypeError, ValueError, ValidationError) as error:
            if isinstance(error, ValidationError):
                return Err(error)
            return Err(ValidationError("context input is invalid", code="context_invalid_input", detail=error))

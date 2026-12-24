"""Property 12: Context budget enforcement (M02 task 11.12).

For every generated Profile, retrieved-memory set, recent-turn set, and
configured budget, the assembled model context never exceeds the budget and
retains the reference selector's higher-priority content.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from mellow.application.context_assembler import (
    ContextAssembler,
    estimate_message_tokens,
)
from mellow.domain.self_model.manifest import CapabilityManifest, build_manifest
from mellow.domain.time_context import TimeContext
from mellow.domain.tooling.registry import ToolRegistry
from mellow.memory.types import (
    LifecycleState,
    MemoryHit,
    MemoryVersionId,
    RecordId,
    SensitivityClass,
    SourceId,
)
from mellow.ports.chat_model import Message
from mellow.profile.projector import SafeProfileSummary
from mellow.shared.types import Err, Ok

AT = datetime(2026, 1, 2, 14, 3, 4, tzinfo=UTC)
PERSONA = "Mellow is a concise fictional assistant."
TIME_CONTEXT = TimeContext(
    AT, AT, "UTC", timedelta(seconds=12.5), False, "2026-01-02", "14:03:04", "afternoon"
)

_PROFILE_FIELDS = ("identity", "activities", "likes", "dislikes")
_RELEVANCES = (0.0, 0.25, 0.5, 0.75, 1.0)
_LIFECYCLES = (
    "active",
    "active",
    "active",
    "paused",
    "in_progress",
    "superseded",
    "forgotten",
)
_SENSITIVITIES = (
    SensitivityClass.NORMAL,
    SensitivityClass.NORMAL,
    SensitivityClass.NORMAL,
    SensitivityClass.PRIVATE,
    SensitivityClass.SENSITIVE,
    SensitivityClass.SECRET,
)


@st.composite
def context_scenarios(draw):
    profile_count = draw(st.integers(min_value=0, max_value=2))
    profile = []
    for index in range(profile_count):
        record_count = draw(st.integers(min_value=0, max_value=2))
        supporting = tuple(
            RecordId(f"profile-{index}-{offset}")
            for offset in range(record_count)
        )
        profile.append(
            SafeProfileSummary(
                draw(st.sampled_from(_PROFILE_FIELDS)),
                supporting,
                draw(st.text(alphabet="abcde ", min_size=1, max_size=30)),
            )
        )
    memory_count = draw(st.integers(min_value=0, max_value=5))
    memories = []
    for index in range(memory_count):
        memories.append(
            (
                draw(st.sampled_from(_RELEVANCES)),
                draw(st.integers(min_value=-3, max_value=3)),
                draw(st.sampled_from(_SENSITIVITIES)),
                draw(st.sampled_from(_LIFECYCLES)),
                draw(st.text(alphabet="abcde ", min_size=1, max_size=45)),
            )
        )
    turn_count = draw(st.integers(min_value=0, max_value=4))
    turns = [
        (
            draw(st.sampled_from(["user", "assistant"])),
            draw(st.text(alphabet="abcde ", min_size=1, max_size=40)),
        )
        for _ in range(turn_count)
    ]
    current_text = draw(st.text(alphabet="abcde ", min_size=1, max_size=25))
    budget = draw(st.integers(min_value=20, max_value=700))
    return profile, memories, turns, current_text, budget


def _json_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _reference_system(
    manifest: CapabilityManifest,
    profile: Sequence[SafeProfileSummary],
    memories: Sequence[MemoryHit],
) -> str:
    elapsed = (
        None
        if TIME_CONTEXT.elapsed_since_previous is None
        else TIME_CONTEXT.elapsed_since_previous.total_seconds()
    )
    payload = {
        "persona": PERSONA,
        "profile": [
            {
                "field": item.field_name,
                "summary": item.summary,
                "supporting_record_ids": [
                    str(record_id) for record_id in item.supporting_record_ids
                ],
            }
            for item in profile
        ],
        "retrieved_memory": [
            {
                "record_id": str(item.record_id),
                "version_id": str(item.version_id),
                "source_id": str(item.source_id),
                "subject": item.subject_key,
                "kind": item.record_kind,
                "relevance": item.relevance_score,
                "created_at": item.created_at.isoformat(),
                "summary": item.safe_summary,
            }
            for item in memories
        ],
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
            "date": TIME_CONTEXT.local_date,
            "local_time": TIME_CONTEXT.local_time,
            "timezone": TIME_CONTEXT.timezone_name,
            "time_of_day": TIME_CONTEXT.time_of_day,
            "elapsed_seconds": elapsed,
        },
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _system_tokens(
    manifest: CapabilityManifest,
    profile: Sequence[SafeProfileSummary],
    memories: Sequence[MemoryHit],
) -> int:
    return estimate_message_tokens(
        Message("system", _reference_system(manifest, profile, memories))
    )


def _reference_selection(
    manifest: CapabilityManifest,
    profile: Sequence[SafeProfileSummary],
    memories: Sequence[MemoryHit],
    turns: Sequence[Message],
    current: Message,
    budget: int,
):
    eligible = [
        hit
        for hit in memories
        if hit.lifecycle is not LifecycleState.FORGOTTEN
        and hit.sensitivity is SensitivityClass.NORMAL
    ]
    ordered = sorted(
        eligible,
        key=lambda item: (
            -item.relevance_score,
            -item.created_at.timestamp(),
            str(item.record_id),
            str(item.version_id),
        ),
    )
    current_cost = estimate_message_tokens(current)
    fixed_cost = _system_tokens(manifest, profile, ()) + current_cost
    if fixed_cost > budget:
        return None
    selected: list[MemoryHit] = []
    for candidate in ordered:
        proposed = [*selected, candidate]
        proposed_cost = _system_tokens(manifest, profile, proposed) + current_cost
        if proposed_cost <= budget:
            selected.append(candidate)
    system = Message("system", _reference_system(manifest, profile, selected))
    system_cost = estimate_message_tokens(system)
    remaining = budget - system_cost - current_cost
    kept_reversed: list[Message] = []
    for message in reversed(turns):
        cost = estimate_message_tokens(message)
        if cost <= remaining:
            kept_reversed.append(message)
            remaining -= cost
    kept = tuple(reversed(kept_reversed))
    estimated = system_cost + sum(
        estimate_message_tokens(message) for message in kept
    ) + current_cost
    omitted_turns = len(turns) - len(kept)
    omitted_memories = len(memories) - len(selected)
    return (
        system,
        kept,
        estimated,
        {
            "budget_tokens": budget,
            "estimated_tokens": estimated,
            "retained_profile": len(profile),
            "retained_turns": len(kept),
            "retained_memories": len(selected),
            "omitted_turns": omitted_turns,
            "omitted_memories": omitted_memories,
            "reduced_context": bool(omitted_turns or omitted_memories),
        },
    )


@given(scenario=context_scenarios())
def test_context_budget_enforcement(scenario) -> None:
    """**Validates: Requirements 4.4, 4.5, 6.2**"""
    profile_items, memory_specs, turn_specs, current_text, budget = scenario
    manifest_result = build_manifest(ToolRegistry(), {}, AT)
    assert isinstance(manifest_result, Ok), manifest_result
    manifest = manifest_result.value

    memories = [
        MemoryHit(
            RecordId(f"record-{index}"),
            MemoryVersionId(f"version-{index}"),
            SourceId(f"source-{index}"),
            relevance,
            AT + timedelta(seconds=offset),
            sensitivity,
            LifecycleState(lifecycle_name),
            safe_summary=summary,
            subject_key="owner",
            record_kind="preference",
        )
        for index, (
            relevance,
            offset,
            sensitivity,
            lifecycle_name,
            summary,
        ) in enumerate(memory_specs)
    ]
    turns = tuple(
        Message(role, content) for role, content in turn_specs
    )
    current = Message("user", current_text)
    assembler = ContextAssembler(PERSONA, budget)
    result = assembler.assemble(
        manifest=manifest,
        time_context=TIME_CONTEXT,
        recent_turns=turns,
        current_message=current,
        profile=tuple(profile_items),
        memories=tuple(memories),
    )
    reference = _reference_selection(
        manifest, tuple(profile_items), memories, turns, current, budget
    )
    if reference is None:
        assert isinstance(result, Err), result
        assert result.error.code == "context_budget_exceeded"
        assert "token budget" in str(result.error)
        return

    system, kept, estimated, expected_diagnostics = reference
    assert isinstance(result, Ok), result
    assembled = result.value
    assert assembled.estimated_tokens == estimated
    assert assembled.estimated_tokens <= budget
    assert assembled.request.messages == (system, *kept, current)
    assert assembled.request.tools == ()
    assert assembled.omitted_turns == expected_diagnostics["omitted_turns"]
    assert assembled.omitted_memories == expected_diagnostics["omitted_memories"]
    assert assembled.reduced_context == expected_diagnostics["reduced_context"]
    assert assembled.diagnostics is not None
    assert assembled.diagnostics.as_dict() == expected_diagnostics

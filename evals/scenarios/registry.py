"""The m01 scenario registry and safe asset validation helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import json
import re

from mellow.evals.harness.models import Baseline, Scenario, ScoreResult
from mellow.shared.types import Ok

GROUPS = (
    "provider_fallback",
    "stream_completion",
    "capability_manifest",
    "paraphrase_routing",
    "unavailable_screen",
    "health_isolation",
    "trace_integrity",
    "trace_safety",
    "memory_recall",
    "memory_privacy",
    "memory_context",
    "memory_provider",
    "memory_backup",
    "memory_scale",
    "self_explanation",
    "capability_arrival",
    "weakness_disclosure",
    "personality_separation",
    "feedback_learning",
)
M02_GROUPS = frozenset({
    "memory_recall",
    "memory_privacy",
    "memory_context",
    "memory_provider",
    "memory_backup",
    "memory_scale",
})
M03_GROUPS = frozenset({
    "self_explanation",
    "capability_arrival",
    "weakness_disclosure",
    "personality_separation",
    "feedback_learning",
})
GROUP_REFERENCES = {
    "memory_recall": (
        "docs/evidence/m02-cp4-retrieval-scale.md",
    ),
    "memory_privacy": (
        "docs/evidence/m02-cp5-sensitivity.md",
    ),
    "memory_context": (
        "docs/evidence/m02-cp4-retrieval-scale.md",
    ),
    "memory_provider": (
        "docs/evidence/m02-cp6-offline-routing.md",
    ),
    "memory_backup": (
        "docs/decisions/0012-o1-encryption-mechanism.md",
        "docs/evidence/m02/o1-encryption-benchmark.json",
    ),
    "memory_scale": (
        "docs/decisions/0012-o1-encryption-mechanism.md",
        "docs/decisions/0013-o2-vector-index-selection.md",
        "docs/decisions/0014-o3-embedder-selection.md",
        "docs/evidence/m02/o1-encryption-benchmark.json",
        "docs/evidence/m02/o2-o3-vector-embedding-benchmark.json",
        "docs/evidence/m02/retrieval-scale-benchmark.json",
    ),
    "self_explanation": (
        "docs/evidence/m03-cp2-self-explanation.md",
    ),
    "capability_arrival": (
        "docs/evidence/m03-cp1-build-history.md",
    ),
    "weakness_disclosure": (
        "docs/evidence/m03-cp3-weakness-awareness.md",
    ),
    "personality_separation": (
        "docs/evidence/m03-cp4-personality.md",
    ),
    "feedback_learning": (
        "docs/evidence/m03-cp5-feedback-learning.md",
    ),
}
BASELINE_PATH = Path(__file__).with_name("baselines.json")
_SAFE_LITERAL = re.compile(r"^[A-Za-z0-9_.:/+ -]{1,120}$")


@dataclass(frozen=True, slots=True)
class ShapeScorer:
    """Score only bounded observation attributes, never raw model output."""

    checks: tuple[tuple[str, object], ...]

    def score(self, observation: object, expected: object) -> ScoreResult:
        del expected
        for name, wanted in self.checks:
            actual = getattr(observation, name, None)
            if actual != wanted:
                return ScoreResult(0.0, False, "shape_mismatch", "expected scripted shape")
        return ScoreResult(1.0, True)


def _scenario(identifier: str, group: str, plan: str, checks: tuple[tuple[str, object], ...], **expected: object) -> Scenario:
    fixture = {
        "fictional": True,
        "execution": "scripted",
        "script_plan": plan,
        "input_shape": "fictional_request",
    }
    result = Scenario.make(identifier, group, fixture, {"shape": expected}, ShapeScorer(checks))
    assert isinstance(result, Ok), result.error
    return result.value


def _memory_scenario(
    identifier: str,
    group: str,
    plan: str,
    checks: tuple[tuple[str, object], ...],
    **expected: object,
) -> Scenario:
    """Build one fictional M02 scenario executed against temporary stores only."""
    fixture = {
        "fictional": True,
        "execution": "memory",
        "memory_plan": plan,
        "input_shape": "fictional_memory_store",
    }
    result = Scenario.make(identifier, group, fixture, {"shape": expected}, ShapeScorer(checks))
    assert isinstance(result, Ok), result.error
    return result.value


def _paraphrase(identifier: str, phrase_class: str, number: int) -> Scenario:
    return _scenario(
        identifier,
        "paraphrase_routing",
        "capability_tool" if phrase_class == "capability" else "screen_tool",
        (("tool_calls", 1),),
        intent_class=phrase_class,
        phrase_case=number,
        decision="capability_status" if phrase_class == "capability" else "screen_observation",
    )


def all_scenarios() -> tuple[Scenario, ...]:
    """Return every m01 scenario in stable identifier order."""
    scenarios = [
        _scenario("fallback-retryable-then-success", "provider_fallback", "retryable_then_success", (("provider_calls", 2), ("fallback_calls", 1)), outcome="fallback_success"),
        _scenario("fallback-fatal-stops", "provider_fallback", "fatal_failure", (("provider_calls", 1), ("fallback_calls", 0)), outcome="fatal_failure"),
        _scenario("stream-normal-completion", "stream_completion", "normal_completion", (("response_kind", "completed"),), outcome="completed"),
        _scenario("stream-truncated-incomplete", "stream_completion", "truncated", (("response_kind", "incomplete"),), outcome="incomplete"),
        _scenario("manifest-registered-availability", "capability_manifest", "manifest_truth", (), registered_available=True, registered_unavailable=True),
        *[_paraphrase(f"route-capability-{index:02d}", "capability", index) for index in range(1, 6)],
        *[_paraphrase(f"route-screen-{index:02d}", "screen", index) for index in range(1, 6)],
        _scenario("screen-registered-but-unavailable", "unavailable_screen", "screen_unavailable", (("tool_calls", 1),), decision="screen_observation", availability="unavailable"),
        _scenario("health-timeout-isolated", "health_isolation", "health_timeout", (), failed_check="fictional_slow_check", healthy_check="fictional_fast_check", service_continues=True),
        _scenario("health-error-isolated", "health_isolation", "health_error", (), failed_check="fictional_raising_check", healthy_check="fictional_fast_check", service_continues=True),
        _scenario("trace-complete-and-ordered", "trace_integrity", "trace_complete", (("trace_id", "present"),), required_order="input.context.model.reply"),
        _scenario("trace-replay-shape", "trace_integrity", "trace_replay", (), replay="same_ordered_shape"),
        _scenario("trace-redacts-configured-secret", "trace_safety", "redaction_check", (), configured_value="runtime_only", leak="absent"),
        _scenario("trace-redacts-body-and-authorization", "trace_safety", "body_redaction_check", (), body="runtime_only", authorization="runtime_only", leak="absent"),
        _memory_scenario("recall-restart", "memory_recall", "restart_recall", (("memory_restarted", True), ("memory_hits", 1), ("memory_digest_preserved", True))),
        _memory_scenario("recall-correction-history", "memory_recall", "correction_history", (("memory_versions", 2), ("memory_history_preserved", True), ("memory_current_updated", True))),
        _memory_scenario("recall-inspection", "memory_recall", "inspection", (("memory_inspect_count", 1), ("memory_inspection_safe", True))),
        _memory_scenario("recall-forgetting", "memory_recall", "forgetting", (("memory_forgotten_matches", 0), ("memory_unrelated_matches", 1))),
        _memory_scenario("recall-profile-citations", "memory_recall", "profile_citations", (("memory_profile_fields", 2), ("memory_citations_valid", True), ("memory_profile_safe", True))),
        _memory_scenario("recall-pause-resume", "memory_recall", "pause_resume", (("memory_paused_matches", 0), ("memory_resumed_matches", 1), ("memory_records_preserved", True))),
        _memory_scenario("recall-filtering", "memory_recall", "retrieval_filtering", (("memory_filtered_hits", 1), ("memory_filtered_excluded", 3))),
        _memory_scenario("privacy-private-mode", "memory_privacy", "private_mode", (("memory_private_persisted", False),)),
        _memory_scenario("privacy-locality", "memory_privacy", "locality_check", (("memory_plaintext_leaks", 0), ("memory_local_route", True))),
        _memory_scenario("context-budget", "memory_context", "budget_check", (("memory_within_budget", True), ("memory_priority_ok", True), ("memory_omitted_positive", True))),
        _memory_scenario("provider-quota-fallback", "memory_provider", "quota_fallback", (("memory_quota_routed", "openrouter"), ("memory_quota_content_free", True))),
        _memory_scenario("provider-offline-local", "memory_provider", "offline_local_routing", (("memory_provider_used", "local"), ("memory_reduced_capability", True))),
        _memory_scenario("backup-restore", "memory_backup", "backup_restore", (("memory_backup_verified", True), ("memory_restore_equal", True), ("memory_plaintext_leaks", 0))),
        _memory_scenario("backup-extra-destination", "memory_backup", "extra_destination", (("memory_extra_destination", True), ("memory_backup_verified", True), ("memory_plaintext_leaks", 0))),
        _memory_scenario("scale-latency-1k", "memory_scale", "scale_1k", (("memory_scale_status", "completed"), ("memory_scale_within_bound", True))),
        _memory_scenario("scale-latency-100k", "memory_scale", "scale_100k", (("memory_scale_status", "completed"), ("memory_scale_within_bound", True))),
        _memory_scenario("scale-latency-1m", "memory_scale", "scale_1m", (("memory_scale_status", "completed"), ("memory_scale_within_bound", True))),
        _memory_scenario("scale-relevance-at-k", "memory_scale", "relevance_at_k", (("memory_scale_status", "completed"), ("memory_relevance_ok", True))),
        # M03 self-awareness scenarios (scripted, fictional data only)
        _scenario("self-explains-from-trace", "self_explanation", "self_explanation_trace", (("tool_calls", 1), ("context_messages", 2)), explanation_complete=True, trace_available=True),
        _scenario("self-explains-unavailable-trace", "self_explanation", "self_explanation_unavailable", (("tool_calls", 0),), explanation_complete=False, trace_available=False),
        _scenario("capability-arrival-announced", "capability_arrival", "capability_arrival", (("tool_calls", 0),), capability_announced=True, manifest_changed=True),
        _scenario("capability-arrival-identical", "capability_arrival", "capability_arrival_identical", (("tool_calls", 0),), capability_announced=False, manifest_changed=False),
        _scenario("weakness-disclosure-below-baseline", "weakness_disclosure", "weakness_disclosure_below", (("tool_calls", 0),), weak_group_disclosed=True, uncertainty_stated=True),
        _scenario("weakness-disclosure-above-baseline", "weakness_disclosure", "weakness_disclosure_above", (("tool_calls", 0),), weak_group_disclosed=False, uncertainty_stated=False),
        _scenario("personality-separation", "personality_separation", "personality_separation", (("tool_calls", 0),), mellow_subject_separated=True, owner_subject_separated=True),
        _scenario("feedback-learning-end-to-end", "feedback_learning", "feedback_learning", (("tool_calls", 0),), feedback_recorded=True, change_gated=True, change_activated=True, change_reverted=True),
    ]
    return tuple(sorted(scenarios, key=lambda item: item.scenario_id))


def _load_baseline_data() -> Mapping[str, object]:
    with BASELINE_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("baseline file must be an object")
    return data


def scenario_groups():
    """Return immutable scenario groups in stable name order for task 7.6."""
    from mellow.evals.harness.models import ScenarioGroup

    by_group = {name: [] for name in GROUPS}
    for item in all_scenarios():
        by_group[item.group].append(item)
    baselines = {item.group: item for item in all_baselines()}
    groups = []
    for name in sorted(GROUPS):
        metadata = {}
        if name in GROUP_REFERENCES:
            metadata["references"] = GROUP_REFERENCES[name]
        built = ScenarioGroup.make(name, by_group[name], baselines[name], metadata=metadata or None)
        if not isinstance(built, Ok):
            raise ValueError("invalid scenario group")
        groups.append(built.value)
    return tuple(groups)


def all_baselines() -> tuple[Baseline, ...]:
    """Load the explicit, unmeasured fictional scripted baseline targets."""
    data = _load_baseline_data()
    rows = data.get("groups")
    if not isinstance(rows, list):
        raise ValueError("baseline groups must be a list")
    baselines: list[Baseline] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("baseline entry must be an object")
        built = Baseline.make(
            row["group"], row["score_threshold"], version=row["version"], reason=row["reason"]
        )
        if not isinstance(built, Ok):
            raise ValueError("invalid baseline entry")
        baselines.append(built.value)
    return tuple(sorted(baselines, key=lambda item: item.group))


def _safe_descriptor(value: object) -> bool:
    if isinstance(value, str):
        return bool(_SAFE_LITERAL.fullmatch(value)) and "secret" not in value.lower() and "token" not in value.lower()
    if isinstance(value, (bool, int, float)) or value is None:
        return True
    if isinstance(value, Mapping):
        return all(_safe_descriptor(key) and _safe_descriptor(item) for key, item in value.items())
    if isinstance(value, (tuple, list)):
        return all(_safe_descriptor(item) for item in value)
    return False


def validate_assets(scenarios: Sequence[Scenario] | None = None, baselines: Sequence[Baseline] | None = None) -> tuple[str, ...]:
    """Return deterministic validation errors for registry and baseline assets."""
    items = tuple(scenarios if scenarios is not None else all_scenarios())
    approved = tuple(baselines if baselines is not None else all_baselines())
    errors: list[str] = []
    ids = [item.scenario_id for item in items]
    if len(ids) != len(set(ids)):
        errors.append("duplicate_scenario_id")
    groups = {item.group for item in items}
    if groups != set(GROUPS):
        errors.append("scenario_groups_incomplete")
    baseline_groups = {item.group for item in approved}
    if baseline_groups != set(GROUPS):
        errors.append("baseline_groups_incomplete")
    for item in items:
        if not _safe_descriptor(item.fixture) or not _safe_descriptor(item.expected):
            errors.append(f"unsafe_descriptor:{item.scenario_id}")
        if not callable(getattr(item.scorer, "score", None)):
            errors.append(f"invalid_scorer:{item.scenario_id}")
    return tuple(sorted(set(errors)))

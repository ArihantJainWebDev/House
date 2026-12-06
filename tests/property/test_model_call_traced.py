"""Property coverage for Design Property 3: model calls are traced exactly once."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from hypothesis import assume, given, strategies as st

from mellow.adapters.provider_fake import ScriptedChatModel, error_script, text_reply
from mellow.adapters.sqlite_trace_store import SqliteTraceStore
from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.layer import ProviderLayer
from mellow.domain.trace.bus import TraceBus
from mellow.domain.trace.emitter import ContextTraceRecorder, TraceEmitter, trace_scope
from mellow.domain.trace.events import EventKind
from mellow.domain.trace.redaction import Redactor
from mellow.ports.chat_model import Message, ModelRef, ModelRequest, ModelTask, UsageReport
from mellow.shared.types import Ok


@dataclass(frozen=True)
class _FixedClock:
    at: datetime

    def now_utc(self) -> datetime:
        return self.at


@dataclass(frozen=True)
class CallScenario:
    """One fictional provider-layer outcome and its expected attempts."""

    outcome: str
    usage: UsageReport | None
    retryable_code: ProviderErrorCode
    fatal_code: ProviderErrorCode


_PROVIDER_NAMES = st.sampled_from(("groq", "openrouter", "nvidia", "local"))
_MODEL_NAMES = st.text(
    alphabet=st.characters(min_codepoint=ord("a"), max_codepoint=ord("z")),
    min_size=1,
    max_size=12,
).map(lambda value: f"fictional-{value}")
_USAGE = st.one_of(
    st.none(),
    st.builds(
        UsageReport,
        prompt_tokens=st.integers(min_value=0, max_value=20_000),
        completion_tokens=st.integers(min_value=0, max_value=20_000),
        total_tokens=st.integers(min_value=0, max_value=40_000),
    ),
)


@st.composite
def call_scenarios(draw: st.DrawFn) -> CallScenario:
    return CallScenario(
        outcome=draw(
            st.sampled_from(
                (
                    "completed",
                    "failed_fatal",
                    "failed_retryable_then_completed",
                    "failed_retryable_then_fatal",
                )
            )
        ),
        usage=draw(_USAGE),
        retryable_code=draw(
            st.sampled_from(
                (
                    ProviderErrorCode.TIMEOUT,
                    ProviderErrorCode.CONNECTION,
                    ProviderErrorCode.RATE_LIMITED,
                    ProviderErrorCode.SERVER_ERROR,
                )
            )
        ),
        fatal_code=draw(
            st.sampled_from(
                (
                    ProviderErrorCode.AUTH,
                    ProviderErrorCode.FORBIDDEN,
                    ProviderErrorCode.NOT_FOUND,
                    ProviderErrorCode.INVALID_REQUEST,
                    ProviderErrorCode.CONFIGURATION,
                )
            )
        ),
    )


def _request() -> ModelRequest:
    return ModelRequest(
        task=ModelTask.CHAT,
        messages=(Message(role="user", content="fictional property-test prompt"),),
    )


def _run_scenario(
    tmp_path: Path,
    scenario: CallScenario,
    first_ref: ModelRef,
    second_ref: ModelRef,
) -> tuple[CallScenario, tuple[dict[str, object], ...]]:
    """Run the real provider, trace emitter, SQLite store, and scripted fakes."""
    clock = _FixedClock(datetime(2025, 1, 1, 12, 0, tzinfo=UTC))
    opened = SqliteTraceStore.open(tmp_path / "trace.sqlite3", clock)
    assert isinstance(opened, Ok), opened
    store = opened.value
    bus = TraceBus()
    emitter = TraceEmitter(store, bus, Redactor(), clock)
    recorder = ContextTraceRecorder()

    first_script = (
        text_reply("fictional reply", usage=scenario.usage)
        if scenario.outcome == "completed"
        else error_script(scenario.fatal_code, first_ref.provider, first_ref.model)
        if scenario.outcome == "failed_fatal"
        else error_script(scenario.retryable_code, first_ref.provider, first_ref.model)
    )
    first_model = ScriptedChatModel(
        (first_script,), provider=first_ref.provider, model=first_ref.model
    )
    models: dict[ModelRef, ScriptedChatModel] = {first_ref: first_model}
    chain = (first_ref,)

    if scenario.outcome.startswith("failed_retryable_then_"):
        second_script = (
            text_reply("fictional fallback reply", usage=scenario.usage)
            if scenario.outcome.endswith("completed")
            else error_script(scenario.fatal_code, second_ref.provider, second_ref.model)
        )
        models[second_ref] = ScriptedChatModel(
            (second_script,), provider=second_ref.provider, model=second_ref.model
        )
        chain = (first_ref, second_ref)

    def factory(ref: ModelRef) -> ScriptedChatModel | None:
        return models[ref]

    layer = ProviderLayer(
        {ModelTask.CHAT: chain}, factory, clock, recorder
    )

    async def consume() -> None:
        trace = emitter.begin()
        with trace_scope(trace):
            request = _request()
            async for _event in layer.stream(request):
                pass
        stored = store.read_trace(trace.trace_id)
        assert isinstance(stored, Ok), stored
        model_events = tuple(
            event.data for event in stored.value if event.kind is EventKind.MODEL_CALL
        )
        nonlocal_result[0] = model_events

    nonlocal_result: list[tuple[dict[str, object], ...]] = [()]
    asyncio.run(consume())
    assert recorder.unattached_records == 0
    assert recorder.failed_records == 0
    store.close()
    return scenario, nonlocal_result[0]


@given(
    scenario=call_scenarios(),
    first_provider=_PROVIDER_NAMES,
    second_provider=_PROVIDER_NAMES,
    first_model=_MODEL_NAMES,
    second_model=_MODEL_NAMES,
)
def test_every_completed_or_failed_model_attempt_has_one_trace_event(
    tmp_path: Path,
    scenario: CallScenario,
    first_provider: str,
    second_provider: str,
    first_model: str,
    second_model: str,
) -> None:
    """**Validates: Requirements 4.6**"""
    first_ref = ModelRef(first_provider, first_model)
    second_ref = ModelRef(second_provider, second_model)
    assume(first_ref != second_ref)
    _, events = _run_scenario(tmp_path, scenario, first_ref, second_ref)

    expected_attempts = 2 if scenario.outcome.startswith("failed_retryable_then_") else 1
    assert len(events) == expected_attempts
    assert [event["provider"] for event in events] == [
        first_provider,
        *([second_provider] if expected_attempts == 2 else []),
    ]
    assert [event["model"] for event in events] == [
        first_model,
        *([second_model] if expected_attempts == 2 else []),
    ]
    assert all(event["task"] == ModelTask.CHAT.value for event in events)
    assert all(isinstance(event["latency_ms"], (int, float)) for event in events)
    assert [event["fallback"] for event in events] == [
        False,
        *([True] if expected_attempts == 2 else []),
    ]

    if scenario.outcome == "completed":
        assert events[0]["outcome"] == "completed"
        expected_usage = scenario.usage
        if expected_usage is None:
            assert events[0]["prompt_tokens"] is None
            assert events[0]["completion_tokens"] is None
            assert events[0]["total_tokens"] is None
        else:
            assert events[0]["prompt_tokens"] == expected_usage.prompt_tokens
            assert events[0]["completion_tokens"] == expected_usage.completion_tokens
            assert events[0]["total_tokens"] == expected_usage.total_tokens
    elif scenario.outcome == "failed_retryable_then_completed":
        assert events[0]["outcome"] == "error"
        assert events[0]["error_code"] == scenario.retryable_code.value
        assert events[1]["outcome"] == "completed"
        expected_usage = scenario.usage
        if expected_usage is None:
            assert events[1]["prompt_tokens"] is None
            assert events[1]["completion_tokens"] is None
            assert events[1]["total_tokens"] is None
        else:
            assert events[1]["prompt_tokens"] == expected_usage.prompt_tokens
            assert events[1]["completion_tokens"] == expected_usage.completion_tokens
            assert events[1]["total_tokens"] == expected_usage.total_tokens
    elif scenario.outcome == "failed_fatal":
        assert events[0]["outcome"] == "error"
        assert events[0]["error_code"] == scenario.fatal_code.value
    else:
        assert events[0]["outcome"] == "error"
        assert events[0]["error_code"] == scenario.retryable_code.value
        assert events[1]["outcome"] == "error"
        assert events[1]["error_code"] == scenario.fatal_code.value

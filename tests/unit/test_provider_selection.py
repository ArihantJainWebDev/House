"""Unit tests for provider chain selection (requirements 4.2, 4.4, 4.5)."""

from __future__ import annotations

import dataclasses

import pytest

from mellow.domain.providers.errors import (
    ProviderError,
    ProviderErrorCode,
    is_retryable,
    safe_message_for,
)
from mellow.domain.providers.selection import (
    Exhausted,
    FailFast,
    TryNext,
    decide_next,
    is_fallback,
    resolve_chain,
)
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.shared.types import Err, Ok

RETRYABLE = [c for c in ProviderErrorCode if is_retryable(c)]
FATAL = [c for c in ProviderErrorCode if not is_retryable(c)]
# No-provider routing failures are planned before any attempt, so they never
# appear as a chain entry failure in decide_next tests.
ROUTING_ONLY = {ProviderErrorCode.NO_PROVIDER}

A = ModelRef("groq", "m-a")
B = ModelRef("openrouter", "m-b")
C = ModelRef("nvidia", "m-c")
CHAIN = (A, B, C)


def fail(code: ProviderErrorCode, ref: ModelRef) -> ProviderError:
    return ProviderError.of(code, ref.provider, ref.model)


def test_table_covers_both_kinds() -> None:
    assert RETRYABLE
    assert FATAL


def test_resolve_chain_returns_configured_order_with_duplicates() -> None:
    chains = {ModelTask.CHAT: [A, B, A], ModelTask.EVALUATION: [C]}
    assert resolve_chain(ModelTask.CHAT, chains) == Ok((A, B, A))
    assert resolve_chain(ModelTask.EVALUATION, chains) == Ok((C,))


@pytest.mark.parametrize("chains", [{}, {ModelTask.CHAT: []}, {ModelTask.EVALUATION: [A]}])
def test_resolve_chain_missing_or_empty_is_configuration_error(chains: dict) -> None:
    result = resolve_chain(ModelTask.CHAT, chains)
    assert isinstance(result, Err)
    assert result.error.code is ProviderErrorCode.CONFIGURATION
    assert result.error.retryable is False


def test_no_failures_tries_first_entry() -> None:
    assert decide_next(CHAIN, []) == TryNext(index=0, ref=A, fallback=False)


@pytest.mark.parametrize("code", RETRYABLE)
def test_retryable_failure_tries_next(code: ProviderErrorCode) -> None:
    decision = decide_next(CHAIN, [fail(code, A)])
    assert decision == TryNext(index=1, ref=B, fallback=True)


@pytest.mark.parametrize("code", FATAL)
def test_fatal_failure_fails_fast_with_entries_remaining(code: ProviderErrorCode) -> None:
    f = fail(code, A)
    decision = decide_next(CHAIN, [f])
    assert decision == FailFast(error=f, attempts=(f,))


@pytest.mark.parametrize("code", RETRYABLE)
def test_all_retryable_exhausts_with_last_code_and_ordered_attempts(
    code: ProviderErrorCode,
) -> None:
    codes = [ProviderErrorCode.TIMEOUT, ProviderErrorCode.RATE_LIMITED, code]
    failures = [fail(c, r) for c, r in zip(codes, CHAIN, strict=True)]
    decision = decide_next(CHAIN, failures)
    assert isinstance(decision, Exhausted)
    assert decision.error.code is code
    assert (decision.error.provider, decision.error.model) == (C.provider, C.model)
    assert decision.attempts == tuple(failures)


def test_single_entry_chain_exhaustion() -> None:
    f = fail(ProviderErrorCode.SERVER_ERROR, A)
    decision = decide_next((A,), [f])
    assert decision == Exhausted(error=f, attempts=(f,))


def test_mixed_retryable_then_fatal_stops_at_fatal() -> None:
    f1 = fail(ProviderErrorCode.TIMEOUT, A)
    f2 = fail(ProviderErrorCode.AUTH, B)
    decision = decide_next(CHAIN, [f1, f2])
    assert decision == FailFast(error=f2, attempts=(f1, f2))


def test_fallback_flag() -> None:
    assert is_fallback(0) is False
    assert is_fallback(1) is True
    f1 = fail(ProviderErrorCode.TIMEOUT, A)
    f2 = fail(ProviderErrorCode.TIMEOUT, B)
    second = decide_next(CHAIN, [f1, f2])
    assert isinstance(second, TryNext)
    assert second.index == 2
    assert second.fallback is True


def test_duplicate_entries_are_each_tried() -> None:
    chain = (A, A)
    f = fail(ProviderErrorCode.TIMEOUT, A)
    assert decide_next(chain, [f]) == TryNext(index=1, ref=A, fallback=True)


def test_misuse_raises_value_error() -> None:
    f = fail(ProviderErrorCode.TIMEOUT, A)
    with pytest.raises(ValueError, match="empty"):
        decide_next((), [])
    with pytest.raises(ValueError, match="more failures"):
        decide_next((A,), [f, f])
    with pytest.raises(ValueError, match="fatal"):
        decide_next(CHAIN, [fail(ProviderErrorCode.AUTH, A), f])


def test_results_are_frozen() -> None:
    f = fail(ProviderErrorCode.TIMEOUT, A)
    for obj in (
        decide_next(CHAIN, []),
        decide_next(CHAIN, [fail(ProviderErrorCode.AUTH, A)]),
        decide_next((A,), [f]),
    ):
        # A real field is rejected with FrozenInstanceError on every Python version.
        field_name = dataclasses.fields(obj)[0].name
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(obj, field_name, None)
        # An unknown name is rejected too, but the exception type depends on the
        # Python version (TypeError on <= 3.12, AttributeError on 3.13+).
        with pytest.raises((AttributeError, TypeError)):
            obj.unknown = 1  # type: ignore[attr-defined]
        assert not hasattr(obj, "unknown")


@pytest.mark.parametrize("code", list(ProviderErrorCode))
def test_aggregate_error_message_is_fixed_safe_message(code: ProviderErrorCode) -> None:
    failures = [fail(ProviderErrorCode.TIMEOUT, A), fail(code, B)]
    decision = decide_next((A, B), failures)
    if is_retryable(code):
        assert isinstance(decision, Exhausted)
    else:
        assert isinstance(decision, FailFast)
    assert decision.error.safe_message == safe_message_for(code)
    assert decision.error.code is code

"""Property tests for ordered provider fallback selection."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode, is_retryable
from mellow.domain.providers.selection import Exhausted, TryNext, decide_next
from mellow.ports.chat_model import ModelRef


_RETRYABLE_CODES = tuple(code for code in ProviderErrorCode if is_retryable(code))
_FICTIONAL_PROVIDERS = st.sampled_from(
    ("fictional-alpha", "fictional-beta", "fictional-gamma", "fictional-delta")
)
_FICTIONAL_MODELS = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Nd")),
    min_size=1,
    max_size=12,
).map(lambda value: f"fictional-model-{value}")
_PROVIDER_CHAINS = st.lists(
    st.builds(ModelRef, provider=_FICTIONAL_PROVIDERS, model=_FICTIONAL_MODELS),
    min_size=1,
    max_size=8,
)
_FAILURE_CODES = st.lists(
    st.sampled_from(_RETRYABLE_CODES), min_size=1, max_size=8
)


def _failure(code: ProviderErrorCode, ref: ModelRef) -> ProviderError:
    return ProviderError.of(code, ref.provider, ref.model)


@settings(max_examples=100, print_blob=True)
@given(chain=_PROVIDER_CHAINS, failure_codes=_FAILURE_CODES)
def test_fallback_uses_first_non_failing_provider_or_one_typed_error(
    chain: list[ModelRef], failure_codes: list[ProviderErrorCode]
) -> None:
    """**Validates: Requirements 4.4**

    Design Property 1: retryable failures advance in chain order, while an
    exhausted chain returns one typed normalized provider error.
    """
    codes = failure_codes[: len(chain)]
    failures = [_failure(code, ref) for code, ref in zip(codes, chain, strict=False)]

    if len(codes) < len(chain):
        decision = decide_next(chain, failures)
        assert isinstance(decision, TryNext)
        assert decision.index == len(codes)
        assert decision.ref == chain[len(codes)]
        assert decision.fallback is (len(codes) > 0)
    else:
        decision = decide_next(chain, failures)
        assert isinstance(decision, Exhausted)
        assert isinstance(decision.error, ProviderError)
        assert decision.error.retryable
        assert decision.error is failures[-1]
        assert decision.attempts == tuple(failures)

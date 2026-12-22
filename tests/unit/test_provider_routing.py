"""Unit tests for provider route planning (requirements 8.2, 8.3, 8.4)."""

from __future__ import annotations

import dataclasses
import pytest

from mellow.domain.providers.errors import ProviderErrorCode
from mellow.domain.providers.routing import plan_route, RoutePlan
from mellow.ports.chat_model import ModelRef
from mellow.shared.types import Err, Ok

GROQ = ModelRef("groq", "g-model")
OPENROUTER = ModelRef("openrouter", "r-model")
NVIDIA = ModelRef("nvidia", "n-model")
LOCAL = ModelRef("local", "llama.cpp")


def test_plan_route_with_no_predicates_returns_chain() -> None:
    result = plan_route((GROQ, OPENROUTER, NVIDIA))
    assert isinstance(result, Ok)
    assert result.value.refs == (GROQ, OPENROUTER, NVIDIA)
    assert result.value.reduced_capability is False


def test_plan_route_empty_chain_no_fallback_is_configuration_error() -> None:
    result = plan_route(())
    assert isinstance(result, Err)
    assert result.error.code is ProviderErrorCode.CONFIGURATION


def test_plan_route_empty_chain_with_fallback_returns_fallback() -> None:
    result = plan_route((), local_fallback=LOCAL, available=lambda p: True, near_limit=lambda p: False)
    assert isinstance(result, Ok)
    assert result.value.refs == (LOCAL,)
    assert result.value.reduced_capability is True


def test_plan_route_available_first_entry_selected() -> None:
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: p == "groq",
        near_limit=lambda p: False,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (GROQ,)
    assert result.value.reduced_capability is False


def test_plan_route_unavailable_entries_skipped() -> None:
    result = plan_route(
        (GROQ, OPENROUTER, NVIDIA),
        available=lambda p: p != "groq",
        near_limit=lambda p: False,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (OPENROUTER, NVIDIA)
    assert result.value.reduced_capability is False


def test_plan_route_near_limit_entries_deprioritized() -> None:
    result = plan_route(
        (GROQ, OPENROUTER, NVIDIA),
        available=lambda p: True,
        near_limit=lambda p: p == "groq",
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (OPENROUTER, NVIDIA, GROQ)
    assert result.value.reduced_capability is False


def test_plan_route_near_limit_with_fallback_preserves_order() -> None:
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: True,
        near_limit=lambda p: p == "groq",
        local_fallback=LOCAL,
    )
    assert isinstance(result, Ok)
    # groq is near-limit so it goes to the back; fallback is only used when
    # no chain entries are usable
    assert result.value.refs == (OPENROUTER, GROQ)
    assert result.value.reduced_capability is False


def test_plan_route_all_unavailable_no_fallback_is_no_provider_error() -> None:
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: False,
        near_limit=lambda p: False,
    )
    assert isinstance(result, Err)
    assert result.error.code is ProviderErrorCode.NO_PROVIDER


def test_plan_route_all_unavailable_with_fallback_uses_fallback() -> None:
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: False,
        near_limit=lambda p: False,
        local_fallback=LOCAL,
    )
    # local fallback is also unavailable -> NO_PROVIDER
    assert isinstance(result, Err)
    assert result.error.code is ProviderErrorCode.NO_PROVIDER


def test_plan_route_all_unavailable_local_fallback_available() -> None:
    # chain entries unavailable, but local fallback available
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: p == "local",
        near_limit=lambda p: False,
        local_fallback=LOCAL,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (LOCAL,)
    assert result.value.reduced_capability is True


def test_plan_route_all_near_limit_fallback_available() -> None:
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: True,
        near_limit=lambda p: True,
        local_fallback=LOCAL,
    )
    assert isinstance(result, Ok)
    # near-limit providers are still attempted before fallback
    assert result.value.refs == (GROQ, OPENROUTER)
    assert result.value.reduced_capability is False


def test_plan_route_local_only_chain_is_not_reduced() -> None:
    result = plan_route(
        (LOCAL,),
        available=lambda p: True,
        near_limit=lambda p: False,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (LOCAL,)
    # Owner deliberately configured local-only; not reduced capability
    assert result.value.reduced_capability is False


def test_plan_route_hosted_configured_but_only_local_served_is_reduced() -> None:
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: p == "local",
        near_limit=lambda p: False,
        local_fallback=LOCAL,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (LOCAL,)
    assert result.value.reduced_capability is True


def test_plan_route_duplicates_preserved() -> None:
    chain = (GROQ, GROQ, OPENROUTER)
    result = plan_route(
        chain,
        available=lambda p: True,
        near_limit=lambda p: False,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == chain


def test_plan_route_local_fallback_unavailable_ignored() -> None:
    result = plan_route(
        (GROQ,),
        available=lambda p: False,
        near_limit=lambda p: False,
        local_fallback=LOCAL,
    )
    assert isinstance(result, Err)
    assert result.error.code is ProviderErrorCode.NO_PROVIDER


def test_plan_route_availability_function_must_be_called_per_provider() -> None:
    calls = []

    def available(p: str) -> bool:
        calls.append(p)
        return p == "openrouter"

    result = plan_route(
        (GROQ, OPENROUTER, NVIDIA),
        available=available,
        near_limit=lambda p: False,
    )
    assert isinstance(result, Ok)
    # available is evaluated twice per provider (once for ready, once for limited)
    assert calls == ["groq", "openrouter", "nvidia", "groq", "openrouter", "nvidia"]


def test_plan_route_near_limit_function_called_per_provider() -> None:
    calls = []

    def near_limit(p: str) -> bool:
        calls.append(p)
        return p == "groq"

    result = plan_route(
        (GROQ, OPENROUTER, NVIDIA),
        available=lambda p: True,
        near_limit=near_limit,
    )
    assert isinstance(result, Ok)
    # near_limit is evaluated twice per provider (once for ready, once for limited)
    assert calls == ["groq", "openrouter", "nvidia", "groq", "openrouter", "nvidia"]


def test_plan_route_preserves_original_order_for_ready_entries() -> None:
    result = plan_route(
        (OPENROUTER, GROQ, NVIDIA),
        available=lambda p: p != "nvidia",
        near_limit=lambda p: False,
    )
    assert isinstance(result, Ok)
    assert result.value.refs == (OPENROUTER, GROQ)


def test_plan_route_threshold_boundary_exact_match_deprioritizes() -> None:
    # This tests the routing predicate receives the right signal; the
    # threshold logic itself is tested in test_accounting.py
    result = plan_route(
        (GROQ, OPENROUTER),
        available=lambda p: True,
        near_limit=lambda p: p == "groq",
    )
    assert isinstance(result, Ok)
    assert result.value.refs[0].provider == "openrouter"


class TestRoutePlan:
    def test_route_plan_is_frozen(self) -> None:
        plan = RoutePlan((GROQ,), False)
        with pytest.raises(dataclasses.FrozenInstanceError):
            plan.refs = (OPENROUTER,)  # type: ignore[misc]

"""Provider route planning: pure quota/availability decision logic (CP6).

No I/O, no clock, no randomness.  The inputs are the configured chain for a
task and two injected predicates over provider names:

* ``available(provider)``: the provider is configured and reachable (a hosted
  provider with a key, or a local endpoint that is up);
* ``near_limit(provider)``: current usage has reached the configured quota
  threshold fraction for that provider (Requirement 8.2).

The output is a :class:`RoutePlan`: the ordered entries to attempt and whether
the plan serves with reduced capability (Requirement 8.4).

Rules (requirements 8.2, 8.3, 8.4)
---------------------------------

* An unavailable entry is never attempted; routing skips it exactly like a
  retryable failure would.
* A near-limit entry is deprioritised to the back of the plan, so the next
  configured provider is tried first.  Near-limit is a preference, not a
  block: a near-limit provider is still attempted when nothing else is
  available.
* If no chain entry is usable but a local fallback is configured and its
  provider is available, the plan is exactly that Local Model and the plan is
  reduced-capability (Requirement 8.3).
* If nothing is usable and no local fallback is available, planning is an
  expected ``NO_PROVIDER`` failure (a safe typed failure, never an exception).
* The plan is reduced-capability when the chain contains Hosted Model
  entries but the plan would serve only Local Model entries.  A chain the
  Owner deliberately configured as local-only is not reduced-capability.

Sensitivity (Requirement 5) is untouched here: the gate runs before any
provider call, so Sensitive Data stays local regardless of quota state.
Planned order preserves duplicates; the attempt loop in ``layer.py`` feeds
failures to ``selection.decide_next`` exactly as before.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode
from mellow.ports.chat_model import ModelRef
from mellow.shared.types import Err, Ok, Result

type AvailabilityPredicate = Callable[[str], bool]
type NearLimitPredicate = Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class RoutePlan:
    """Ordered entries to attempt, plus the reduced-capability flag."""

    refs: tuple[ModelRef, ...]
    reduced_capability: bool


def plan_route(
    chain: Sequence[ModelRef],
    *,
    available: AvailabilityPredicate | None = None,
    near_limit: NearLimitPredicate | None = None,
    local_fallback: ModelRef | None = None,
) -> Result[RoutePlan, ProviderError]:
    """Plan one call's route over ``chain`` (which may be empty).

    An empty chain with no local fallback is the M01 ``configuration``
    failure.  An empty or fully unusable chain with an unusable fallback is
    the safe typed ``provider_unavailable`` failure.
    """
    entries = tuple(chain)
    if not entries and local_fallback is None:
        return Err(ProviderError.of(ProviderErrorCode.CONFIGURATION, "", ""))

    avail = available or (lambda _p: True)
    near = near_limit or (lambda _p: False)

    ready = [ref for ref in entries if avail(ref.provider) and not near(ref.provider)]
    limited = [ref for ref in entries if avail(ref.provider) and near(ref.provider)]
    ordered = (*ready, *limited)
    if ordered:
        hosted_configured = any(ref.provider != "local" for ref in entries)
        hosted_served = any(ref.provider != "local" for ref in ordered)
        return Ok(RoutePlan(ordered, bool(hosted_configured and not hosted_served)))
    if local_fallback is not None and avail(local_fallback.provider):
        return Ok(RoutePlan((local_fallback,), True))
    return Err(ProviderError.of(ProviderErrorCode.NO_PROVIDER, "", ""))

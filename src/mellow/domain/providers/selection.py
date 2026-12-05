"""Provider chain selection: pure decision logic.

No I/O, no clock, no randomness. The chain and the recorded failure outcomes
are inputs. The async Provider Layer feeds this module what happened and acts
on the returned ``Decision``.

Usage by the Provider Layer::

    chain = resolve_chain(task, chains)          # Ok(tuple[ModelRef, ...]) or Err(ProviderError)
    failures: list[ProviderError] = []
    while True:
        decision = decide_next(chain, failures)
        match decision:
            case TryNext(index=i, ref=ref, fallback=is_fb): ...   # call ref; on failure append
            case FailFast(error=e, attempts=a): ...               # stop, return e
            case Exhausted(error=e, attempts=a): ...              # stop, return e

Rules (requirements 4.2, 4.4, 4.5):

* No failures yet: try the first entry.
* The last failure is fatal: ``FailFast``. Later entries are never tried, so a
  misconfiguration is not hidden behind a fallback.
* The last failure is retryable and entries remain: try the next entry.
* The last failure is retryable and no entries remain: ``Exhausted``.

The error on ``FailFast`` and ``Exhausted`` is a single ``ProviderError`` with
the code, provider and model of the LAST failure. Its text is the fixed safe
message of that code from ``errors.py``, never concatenated provider text.
``attempts`` holds every failure in order, each already safe, for the trace.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from mellow.domain.providers.errors import ProviderError, ProviderErrorCode
from mellow.ports.chat_model import ModelRef, ModelTask
from mellow.shared.types import Err, Ok, Result


def resolve_chain(
    task: ModelTask,
    chains: Mapping[ModelTask, Sequence[ModelRef]],
) -> Result[tuple[ModelRef, ...], ProviderError]:
    """Return the configured chain for ``task`` in order, duplicates preserved.

    A missing or empty chain is an expected failure: ``Err`` with a
    ``configuration`` ``ProviderError``. The error carries no provider or model
    because none is configured.
    """
    chain = tuple(chains.get(task, ()))
    if not chain:
        return Err(ProviderError.of(ProviderErrorCode.CONFIGURATION, "", ""))
    return Ok(chain)


@dataclass(frozen=True, slots=True)
class TryNext:
    """Attempt ``ref`` next. ``index`` is its position in the chain.

    ``fallback`` is true when ``index > 0`` (requirement 4.6 trace field).
    """

    index: int
    ref: ModelRef
    fallback: bool


@dataclass(frozen=True, slots=True)
class FailFast:
    """The last failure was fatal. Stop and return ``error``; try nothing else."""

    error: ProviderError
    attempts: tuple[ProviderError, ...]


@dataclass(frozen=True, slots=True)
class Exhausted:
    """Every entry failed with a retryable error. Return the single ``error``."""

    error: ProviderError
    attempts: tuple[ProviderError, ...]


type Decision = TryNext | FailFast | Exhausted


def is_fallback(index: int) -> bool:
    """True when the entry at ``index`` is not the first in the chain."""
    return index > 0


def decide_next(chain: Sequence[ModelRef], failures: Sequence[ProviderError]) -> Decision:
    """Decide what to do after the recorded ``failures`` (``failures[i]`` is ``chain[i]``'s).

    Raises ``ValueError`` for caller bugs: an empty chain, more failures than
    entries, or a fatal failure that is not the last one recorded (the caller
    should have stopped there).
    """
    if not chain:
        raise ValueError("chain must not be empty")
    if len(failures) > len(chain):
        raise ValueError("more failures than chain entries")
    if any(not f.retryable for f in failures[:-1]):
        raise ValueError("a fatal failure must be the last recorded failure")

    if not failures:
        return TryNext(index=0, ref=chain[0], fallback=False)

    attempts = tuple(failures)
    last = attempts[-1]
    if not last.retryable:
        return FailFast(error=last, attempts=attempts)

    next_index = len(attempts)
    if next_index < len(chain):
        return TryNext(index=next_index, ref=chain[next_index], fallback=is_fallback(next_index))
    return Exhausted(error=last, attempts=attempts)

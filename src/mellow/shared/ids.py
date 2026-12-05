"""Typed identifiers for traces, runs and requests.

Identifiers are opaque strings: callers must not parse them or infer
meaning (time, order, origin) from their content. Randomness is injectable
so tests are deterministic; the default source is ``uuid.uuid4``.
"""

from __future__ import annotations

import random
import uuid
from typing import NewType

TraceId = NewType("TraceId", str)
RunId = NewType("RunId", str)
RequestId = NewType("RequestId", str)


def _new_hex(rng: random.Random | None) -> str:
    if rng is None:
        return uuid.uuid4().hex
    return f"{rng.getrandbits(128):032x}"


def new_trace_id(rng: random.Random | None = None) -> TraceId:
    """Return a new opaque trace id. Pass a seeded ``random.Random`` for determinism."""
    return TraceId(_new_hex(rng))


def new_run_id(rng: random.Random | None = None) -> RunId:
    """Return a new opaque run id. Pass a seeded ``random.Random`` for determinism."""
    return RunId(_new_hex(rng))


def new_request_id(rng: random.Random | None = None) -> RequestId:
    """Return a new opaque request id. Pass a seeded ``random.Random`` for determinism."""
    return RequestId(_new_hex(rng))

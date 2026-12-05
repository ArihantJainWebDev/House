import random

from mellow.shared.ids import new_request_id, new_run_id, new_trace_id


def test_default_ids_are_unique_strings() -> None:
    ids = {new_trace_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(isinstance(i, str) and len(i) == 32 for i in ids)


def test_injected_source_is_deterministic() -> None:
    a = [new_trace_id(random.Random(7)), new_run_id(random.Random(7)), new_request_id(random.Random(7))]
    b = [new_trace_id(random.Random(7)), new_run_id(random.Random(7)), new_request_id(random.Random(7))]
    assert a == b


def test_shared_source_advances() -> None:
    rng = random.Random(1)
    assert new_run_id(rng) != new_run_id(rng)

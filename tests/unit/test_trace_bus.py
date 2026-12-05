"""TraceBus: fan-out, bounded drop-oldest delivery, lifecycle and thread safety (task 3.4).

Async cases are driven with ``asyncio.run`` (pytest-asyncio is not installed).
Nothing asserts on wall-clock time. ``asyncio.wait_for`` only guards against a
hung test and is never what a test measures.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime

import pytest

from mellow.domain.trace.bus import TraceBus, TraceSubscription
from mellow.domain.trace.events import EventKind, TraceEvent, make_event
from mellow.shared.types import Ok

T0 = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)
GUARD_SECONDS = 30


def ev(seq: int, trace: str = "t1") -> TraceEvent:
    made = make_event(trace, seq, T0, EventKind.REPLY_DELTA, {"chars": 1})
    assert isinstance(made, Ok)
    return made.value


async def drain(sub: TraceSubscription) -> list[TraceEvent]:
    """Read until the subscription ends."""
    return await asyncio.wait_for(_collect(sub), GUARD_SECONDS)


async def _collect(sub: TraceSubscription) -> list[TraceEvent]:
    return [e async for e in sub]


def seqs(events: list[TraceEvent]) -> list[int]:
    return [e.seq for e in events]


# --- fan-out and order ------------------------------------------------------


def test_every_subscriber_gets_every_event_in_order() -> None:
    async def main() -> tuple[list[int], list[int]]:
        bus = TraceBus()
        a, b = bus.subscribe(), bus.subscribe()
        for n in range(1, 6):
            bus.publish(ev(n))
        bus.close()
        return seqs(await drain(a)), seqs(await drain(b))

    first, second = asyncio.run(main())
    assert first == second == [1, 2, 3, 4, 5]


def test_waiting_consumer_receives_events_published_later() -> None:
    async def main() -> list[int]:
        bus = TraceBus()
        sub = bus.subscribe()
        task = asyncio.ensure_future(_collect(sub))
        await asyncio.sleep(0)  # let the consumer start waiting
        for n in range(1, 4):
            bus.publish(ev(n))
            await asyncio.sleep(0)
        bus.close()
        return seqs(await asyncio.wait_for(task, GUARD_SECONDS))

    assert asyncio.run(main()) == [1, 2, 3]


def test_subscribe_outside_a_running_loop_then_iterate() -> None:
    bus = TraceBus()
    sub = bus.subscribe()  # no loop running here
    bus.publish(ev(1))
    bus.close()
    assert seqs(asyncio.run(drain(sub))) == [1]


def test_subscriber_added_later_sees_only_later_events() -> None:
    async def main() -> list[int]:
        bus = TraceBus()
        bus.publish(ev(1))
        late = bus.subscribe()
        bus.publish(ev(2))
        bus.close()
        return seqs(await drain(late))

    assert asyncio.run(main()) == [2]


# --- bounded delivery -------------------------------------------------------


def test_full_buffer_drops_oldest_and_counts_it() -> None:
    async def main() -> tuple[list[int], int]:
        bus = TraceBus()
        sub = bus.subscribe(max_buffered=3)
        for n in range(1, 11):
            bus.publish(ev(n))
        dropped = sub.dropped
        bus.close()
        return seqs(await drain(sub)), dropped

    kept, dropped = asyncio.run(main())
    assert kept == [8, 9, 10]
    assert dropped == 7


def test_publish_never_blocks_on_a_subscriber_that_never_reads() -> None:
    # publish is a plain synchronous call: if it waited for the consumer this
    # loop could never finish with nobody reading.
    bus = TraceBus()
    idle = bus.subscribe(max_buffered=2)
    for n in range(1, 5001):
        bus.publish(ev(n))
    assert idle.dropped == 4998
    assert not idle.closed


def test_a_stalled_subscriber_does_not_affect_another() -> None:
    async def main() -> tuple[list[int], int, int]:
        bus = TraceBus()
        stalled = bus.subscribe(max_buffered=1)
        healthy = bus.subscribe(max_buffered=100)
        for n in range(1, 21):
            bus.publish(ev(n))
        bus.close()
        return seqs(await drain(healthy)), healthy.dropped, stalled.dropped

    got, healthy_dropped, stalled_dropped = asyncio.run(main())
    assert got == list(range(1, 21))
    assert healthy_dropped == 0
    assert stalled_dropped == 19


def test_dropped_starts_at_zero() -> None:
    assert TraceBus().subscribe().dropped == 0


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3"])
def test_invalid_buffer_size_is_a_programming_error(bad: object) -> None:
    with pytest.raises(ValueError):
        TraceBus().subscribe(max_buffered=bad)  # type: ignore[arg-type]


# --- lifecycle --------------------------------------------------------------


def test_closed_subscription_receives_nothing_more_and_ends_cleanly() -> None:
    async def main() -> tuple[list[int], list[int]]:
        bus = TraceBus()
        a, b = bus.subscribe(), bus.subscribe()
        bus.publish(ev(1))
        a.close()
        bus.publish(ev(2))
        bus.close()
        return seqs(await drain(a)), seqs(await drain(b))

    gone, kept = asyncio.run(main())
    assert gone == []  # buffer discarded on unsubscribe
    assert kept == [1, 2]


def test_close_is_idempotent_and_updates_subscriber_count() -> None:
    bus = TraceBus()
    sub = bus.subscribe()
    other = bus.subscribe()
    assert bus.subscriber_count == 2
    sub.close()
    sub.close()
    assert sub.closed
    assert bus.subscriber_count == 1
    other.close()
    assert bus.subscriber_count == 0


def test_unsubscribe_from_inside_the_loop_that_reads_it() -> None:
    async def main() -> list[int]:
        bus = TraceBus()
        sub = bus.subscribe()
        for n in range(1, 6):
            bus.publish(ev(n))
        got: list[int] = []
        async for event in sub:
            got.append(event.seq)
            if event.seq == 2:
                sub.close()
        return got

    assert asyncio.run(main()) == [1, 2]


def test_close_wakes_a_consumer_that_is_waiting() -> None:
    async def main() -> list[int]:
        bus = TraceBus()
        sub = bus.subscribe()
        task = asyncio.ensure_future(_collect(sub))
        await asyncio.sleep(0)
        sub.close()
        return seqs(await asyncio.wait_for(task, GUARD_SECONDS))

    assert asyncio.run(main()) == []


def test_bus_close_ends_all_iterators_after_delivering_buffered_events() -> None:
    async def main() -> tuple[list[int], list[int], int]:
        bus = TraceBus()
        a, b = bus.subscribe(), bus.subscribe()
        waiting = asyncio.ensure_future(_collect(b))
        bus.publish(ev(1))
        bus.publish(ev(2))
        await asyncio.sleep(0)
        bus.close()
        return (
            seqs(await drain(a)),
            seqs(await asyncio.wait_for(waiting, GUARD_SECONDS)),
            bus.subscriber_count,
        )

    first, second, count = asyncio.run(main())
    assert first == [1, 2]
    assert second == [1, 2]
    assert count == 0


def test_bus_close_is_idempotent_and_publish_after_close_is_a_no_op() -> None:
    async def main() -> list[int]:
        bus = TraceBus()
        sub = bus.subscribe()
        bus.publish(ev(1))
        bus.close()
        bus.close()
        assert bus.closed
        bus.publish(ev(2))  # must not raise, must not deliver
        return seqs(await drain(sub))

    assert asyncio.run(main()) == [1]


def test_subscribing_to_a_closed_bus_returns_an_already_ended_subscription() -> None:
    async def main() -> tuple[list[int], bool, int]:
        bus = TraceBus()
        bus.close()
        sub = bus.subscribe()
        bus.publish(ev(1))
        return seqs(await drain(sub)), sub.closed, bus.subscriber_count

    got, closed, count = asyncio.run(main())
    assert (got, closed, count) == ([], True, 0)


def test_publish_to_closed_subscription_does_not_raise() -> None:
    bus = TraceBus()
    sub = bus.subscribe()
    sub.close()
    bus.publish(ev(1))
    assert sub.dropped == 0


def test_context_managers_unsubscribe() -> None:
    async def main() -> tuple[int, int]:
        bus = TraceBus()
        with bus.subscribe() as sync_sub:
            assert bus.subscriber_count == 1
        async with bus.subscribe() as async_sub:
            assert bus.subscriber_count == 1
            bus.publish(ev(1))
            first = await asyncio.wait_for(async_sub.__anext__(), GUARD_SECONDS)
        assert sync_sub.closed and async_sub.closed
        return bus.subscriber_count, first.seq

    assert asyncio.run(main()) == (0, 1)


def test_a_cancelled_consumer_can_resume_without_losing_events() -> None:
    async def main() -> int:
        bus = TraceBus()
        sub = bus.subscribe()
        waiting = asyncio.ensure_future(sub.__anext__())
        await asyncio.sleep(0)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        bus.publish(ev(7))
        return (await asyncio.wait_for(sub.__anext__(), GUARD_SECONDS)).seq

    assert asyncio.run(main()) == 7


def test_two_concurrent_consumers_of_one_subscription_is_a_programming_error() -> None:
    async def main() -> None:
        bus = TraceBus()
        sub = bus.subscribe()
        first = asyncio.ensure_future(sub.__anext__())
        await asyncio.sleep(0)
        with pytest.raises(RuntimeError):
            await sub.__anext__()
        sub.close()
        with pytest.raises(StopAsyncIteration):
            await asyncio.wait_for(first, GUARD_SECONDS)

    asyncio.run(main())


# --- thread safety (decision: publish may be called from any thread) ---------


def test_publish_from_another_thread_reaches_a_waiting_consumer_in_order() -> None:
    total = 200

    async def main() -> list[int]:
        bus = TraceBus()
        sub = bus.subscribe(max_buffered=total)
        consumer = asyncio.ensure_future(_collect(sub))
        await asyncio.sleep(0)  # the consumer is now (or about to be) waiting

        def worker() -> None:
            for n in range(1, total + 1):
                bus.publish(ev(n))
            bus.close()

        thread = threading.Thread(target=worker)
        thread.start()
        try:
            return seqs(await asyncio.wait_for(consumer, GUARD_SECONDS))
        finally:
            thread.join()

    assert asyncio.run(main()) == list(range(1, total + 1))


def test_concurrent_publishers_lose_nothing_but_counted_drops_and_keep_per_trace_order() -> None:
    per_thread = 300

    async def main() -> tuple[list[TraceEvent], int]:
        bus = TraceBus()
        sub = bus.subscribe(max_buffered=8)
        consumer = asyncio.ensure_future(_collect(sub))
        await asyncio.sleep(0)

        def worker(trace: str) -> None:
            for n in range(1, per_thread + 1):
                bus.publish(ev(n, trace))

        threads = [threading.Thread(target=worker, args=(f"trace{i}",)) for i in range(3)]
        for t in threads:
            t.start()
        loop = asyncio.get_running_loop()
        for t in threads:
            await loop.run_in_executor(None, t.join)
        bus.close()
        received = await asyncio.wait_for(consumer, GUARD_SECONDS)
        return received, sub.dropped

    received, dropped = asyncio.run(main())
    assert len(received) + dropped == 3 * per_thread
    for trace in ("trace0", "trace1", "trace2"):
        mine = [e.seq for e in received if str(e.trace_id) == trace]
        assert mine == sorted(set(mine))  # strictly increasing: order kept, no duplicates


def test_publish_after_the_consumer_loop_has_closed_does_not_raise() -> None:
    bus = TraceBus()
    sub = bus.subscribe()

    async def start_waiting() -> None:
        asyncio.ensure_future(sub.__anext__())
        await asyncio.sleep(0)
        # leave the loop with the consumer still waiting; asyncio.run cancels it

    asyncio.run(start_waiting())
    bus.publish(ev(1))  # the consumer's loop is gone; publish must still succeed
    bus.close()

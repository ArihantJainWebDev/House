"""In-process trace bus: live fan-out of emitted events to subscribers.

The emitter (task 3.4) persists an event and then ``publish``es it here. The
WebSocket relay behind the Trace terminal (task 6.1) and any other live
consumer ``subscribe``. Nothing in this module reads a clock, draws a random
number, logs, or prints.

Delivery policy: bounded, drop-oldest, never blocking
-----------------------------------------------------
Each subscription owns a buffer of at most ``max_buffered`` events. When
``publish`` finds a buffer full it removes that subscription's OLDEST event,
adds one to the subscription's ``dropped`` counter and stores the new event.
The publisher (the request being handled) is never slowed by a consumer, and a
consumer that falls behind sees the most recent events plus a count of how many
it missed. The Trace CLI (task 6.3) shows a gap warning when ``dropped``
grows. Dropping affects only the live copy: the Trace Store keeps every event.

Lifecycle
---------
- ``TraceSubscription.close()`` (or leaving its ``with`` / ``async with``
  block) unsubscribes. The buffer is discarded, nothing further arrives, and
  the iterator ends cleanly (``StopAsyncIteration``). It is idempotent and safe
  to call from inside the ``async for`` loop that is reading the subscription.
- ``TraceBus.close()`` ends every subscription. Events already buffered are
  still delivered first, then the iterators end, so a relay sees the tail of
  the trace. ``publish`` after ``close`` is a silent no-op.
- ``subscribe`` on a closed bus does not raise: it returns a subscription that
  has already ended, so a client that connects during shutdown just sees an
  empty stream.
- Each subscriber sees events in the order they were published. One slow or
  closed subscriber never affects another; every subscription has its own
  buffer and lock.
- A subscription has ONE consumer. A second concurrent ``__anext__`` raises
  ``RuntimeError`` (a programming error).

Thread safety (decision: ``publish`` may be called from any thread)
-------------------------------------------------------------------
The Core Service is a single asyncio loop today, but m02 adds background
workers that emit ``health.changed`` events from other threads. Rejecting
foreign threads with a guard would push that problem onto every worker, so
``publish`` is thread-safe instead. Each subscription keeps its buffer behind a
small ``threading.Lock``; a consumer waiting in ``__anext__`` is woken with
``loop.call_soon_threadsafe`` on the loop it is running on (found at wait time,
so ``subscribe`` itself may be called outside any loop). The locks are never
nested: the bus lock only guards the subscriber list and is released before any
subscription lock is taken, and a subscription lock is released before the bus
lock is taken, so there is no lock-order deadlock. ``publish`` does no I/O and
holds a lock only for a deque append, so it stays non-blocking.

Ordering across threads is per subscription in the order of lock acquisition.
Events of one trace stay in sequence order because the emitter publishes them
while holding that trace's lock.

Python 3.12 compatible: no ``asyncio.Queue.shutdown`` and no ``TaskGroup``.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from collections.abc import Callable
from types import TracebackType
from typing import Final, Self

from mellow.domain.trace.events import TraceEvent

DEFAULT_MAX_BUFFERED: Final = 1024

type _Waiter = tuple[asyncio.AbstractEventLoop, asyncio.Future[None]]


def _resolve(future: asyncio.Future[None]) -> None:
    if not future.done():
        future.set_result(None)


def _wake(waiter: _Waiter | None) -> None:
    """Wake a waiting consumer from any thread. Never raises."""
    if waiter is None:
        return
    loop, future = waiter
    try:
        loop.call_soon_threadsafe(_resolve, future)
    except RuntimeError:
        pass  # the consumer's loop is closed; nobody is left to wake


class TraceSubscription:
    """One consumer's view of the bus: an async iterator of ``TraceEvent``.

    Obtain it from ``TraceBus.subscribe``; do not construct it directly.
    """

    def __init__(self, max_buffered: int, on_close: Callable[[TraceSubscription], None]) -> None:
        self._max = max_buffered
        self._on_close = on_close
        self._lock = threading.Lock()
        self._buffer: deque[TraceEvent] = deque()
        self._closed = False
        self._dropped = 0
        self._waiter: _Waiter | None = None

    @property
    def dropped(self) -> int:
        """How many events this subscription missed because its buffer was full."""
        return self._dropped

    @property
    def closed(self) -> bool:
        """True once the subscription has ended (events may still be buffered after a bus close)."""
        return self._closed

    # -- called by the bus ----------------------------------------------------

    def _offer(self, event: TraceEvent) -> None:
        with self._lock:
            if self._closed:
                return
            if len(self._buffer) >= self._max:
                self._buffer.popleft()
                self._dropped += 1
            self._buffer.append(event)
            waiter, self._waiter = self._waiter, None
        _wake(waiter)

    def _end(self, *, discard: bool) -> None:
        with self._lock:
            self._closed = True
            if discard:
                self._buffer.clear()
            waiter, self._waiter = self._waiter, None
        _wake(waiter)

    # -- consumer API ---------------------------------------------------------

    def close(self) -> None:
        """Unsubscribe. Discards buffered events and ends the iterator. Idempotent."""
        self._end(discard=True)
        self._on_close(self)

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> TraceEvent:
        while True:
            with self._lock:
                if self._buffer:
                    return self._buffer.popleft()
                if self._closed:
                    raise StopAsyncIteration
                if self._waiter is not None:
                    raise RuntimeError("a trace subscription supports one consumer at a time")
                loop = asyncio.get_running_loop()
                future: asyncio.Future[None] = loop.create_future()
                self._waiter = (loop, future)
            try:
                await future
            except BaseException:
                with self._lock:
                    if self._waiter is not None and self._waiter[1] is future:
                        self._waiter = None
                raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class TraceBus:
    """Fan-out of published events to any number of subscriptions. See the module docstring."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscriptions: list[TraceSubscription] = []
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def subscriber_count(self) -> int:
        """Number of live subscriptions."""
        with self._lock:
            return len(self._subscriptions)

    def subscribe(self, *, max_buffered: int = DEFAULT_MAX_BUFFERED) -> TraceSubscription:
        """Add a subscription that buffers up to ``max_buffered`` (>= 1) events.

        Raises ``ValueError`` for an invalid size (a programming error). On a
        closed bus returns a subscription that has already ended.
        """
        if isinstance(max_buffered, bool) or not isinstance(max_buffered, int) or max_buffered < 1:
            raise ValueError("max_buffered must be an integer >= 1")
        subscription = TraceSubscription(max_buffered, self._discard)
        with self._lock:
            closed = self._closed
            if not closed:
                self._subscriptions.append(subscription)
        if closed:
            subscription._end(discard=True)
        return subscription

    def publish(self, event: TraceEvent) -> None:
        """Offer ``event`` to every live subscription. Non-blocking; never raises for
        a slow, closed or broken subscriber. A no-op after ``close``.
        """
        with self._lock:
            if self._closed:
                return
            targets = tuple(self._subscriptions)
        for subscription in targets:
            subscription._offer(event)

    def close(self) -> None:
        """End every subscription (buffered events are still delivered). Idempotent."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            targets, self._subscriptions = tuple(self._subscriptions), []
        for subscription in targets:
            subscription._end(discard=False)

    def _discard(self, subscription: TraceSubscription) -> None:
        with self._lock:
            try:
                self._subscriptions.remove(subscription)
            except ValueError:
                pass

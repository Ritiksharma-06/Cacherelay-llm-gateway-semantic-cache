import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

_timers: ContextVar[tuple[tuple[asyncio.Timeout, float], ...]] = ContextVar(
    "request_timers", default=()
)


def remaining(deadline: float) -> float:
    # Awaiting a ready result may never run the timeout callback. Use the
    # high-resolution monotonic clock and pass relative durations to asyncio.
    seconds = deadline - time.perf_counter()
    if seconds <= 0:
        raise TimeoutError
    return seconds


@asynccontextmanager
async def deadline_timeout(deadline: float) -> AsyncIterator[None]:
    """Track request, leader and attempt budgets across child tasks."""
    timer = asyncio.timeout(remaining(deadline))
    previous = _timers.set((*_timers.get(), (timer, deadline)))
    try:
        async with timer:
            yield
    finally:
        _timers.reset(previous)


def enclosing_timeout_expired() -> bool:
    return any(timer.expired() for timer, _ in _timers.get())


def check_dispatch_deadline() -> None:
    # A new I/O task can first run after its caller's budget has expired,
    # even before the event loop has serviced the timer callback.
    for timer, deadline in _timers.get():
        if timer.expired():
            raise TimeoutError
        remaining(deadline)

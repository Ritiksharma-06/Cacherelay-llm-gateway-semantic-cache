import time


def remaining(deadline: float) -> float:
    # Awaiting a ready result may never run the timeout callback. Use the
    # high-resolution monotonic clock and pass relative durations to asyncio.
    seconds = deadline - time.perf_counter()
    if seconds <= 0:
        raise TimeoutError
    return seconds

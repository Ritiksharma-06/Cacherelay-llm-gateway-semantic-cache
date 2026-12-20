import time
from enum import StrEnum

from app.telemetry import Metrics, route_event


class State(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """One event loop. Admission and completion never suspend between state changes."""

    def __init__(
        self, provider: str, model: str, threshold: int, cooldown: float, metrics: Metrics
    ) -> None:
        self.route = (provider, model)
        self.threshold = threshold
        self.cooldown = cooldown
        self.metrics = metrics
        self.state = State.CLOSED
        self.failures = 0
        self.reopen_at = 0.0
        self.epoch = 0
        self._observe()

    def _observe(self) -> None:
        for state in State:
            self.metrics.breaker_state.labels(*self.route, state).set(int(self.state == state))

    def _transition(self, state: State) -> None:
        self.epoch += 1
        self.state = state
        self.failures = 0
        self._observe()
        self.metrics.transitions.labels(*self.route, state).inc()
        route_event("circuit_transition", *self.route, state=state)

    def enter(self) -> int | None:
        if self.state == State.OPEN and time.perf_counter() >= self.reopen_at:
            self._transition(State.HALF_OPEN)
        elif self.state != State.CLOSED:
            self.metrics.rejected.labels(*self.route, self.state).inc()
            route_event("circuit_rejected", *self.route, state=self.state)
            return None
        return self.epoch

    def finish(self, epoch: int, success: bool | None) -> None:
        # Late completions from an earlier closed period cannot close a newer circuit.
        if epoch != self.epoch:
            return
        if success:
            self.failures = 0
            if self.state == State.HALF_OPEN:
                self._transition(State.CLOSED)
        elif success is False:
            self.failures += 1
            if self.state == State.HALF_OPEN or self.failures >= self.threshold:
                self.reopen_at = time.perf_counter() + self.cooldown
                self._transition(State.OPEN)
        elif self.state == State.HALF_OPEN:
            # Cancellation or client error releases the sole probe immediately.
            self.reopen_at = time.perf_counter()
            self._transition(State.OPEN)

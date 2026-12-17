"""Resilient HTTP client for service-to-service calls."""
import logging
import threading
import time

import httpx
from prometheus_client import Counter, Gauge

log = logging.getLogger("resilience")

CB_STATE = Gauge("circuit_breaker_state", "0=closed 1=half_open 2=open", ["target"])
CALLS = Counter("downstream_calls_total", "Downstream calls", ["target", "outcome"])


class Unavailable(Exception):
    """Downstream service cannot be used right now (down, too slow, breaker open, bulkhead full)."""


class CircuitBreaker:
    CLOSED, HALF_OPEN, OPEN = "closed", "half_open", "open"

    def __init__(self, name: str, fail_threshold: int = 3, reset_seconds: float = 15.0):
        self.name, self.fail_threshold, self.reset_seconds = name, fail_threshold, reset_seconds
        self.state, self.failures, self.opened_at = self.CLOSED, 0, 0.0
        self._lock = threading.Lock()
        CB_STATE.labels(name).set(0)

    def _set(self, state: str) -> None:
        if state != self.state:
            log.warning("circuit breaker [%s] %s -> %s", self.name, self.state, state)
        self.state = state
        CB_STATE.labels(self.name).set({self.CLOSED: 0, self.HALF_OPEN: 1, self.OPEN: 2}[state])

    def before_call(self) -> None:
        with self._lock:
            if self.state == self.OPEN:
                if time.monotonic() - self.opened_at >= self.reset_seconds:
                    self._set(self.HALF_OPEN)  # let one trial call through
                else:
                    CALLS.labels(self.name, "rejected_open").inc()
                    raise Unavailable(f"circuit breaker open for '{self.name}'")

    def on_success(self) -> None:
        with self._lock:
            self.failures = 0
            self._set(self.CLOSED)

    def on_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.state == self.HALF_OPEN or self.failures >= self.fail_threshold:
                self.opened_at = time.monotonic()
                self._set(self.OPEN)


class ResilientClient:
    def __init__(self, name: str, base_url: str, timeout: float = 2.0, retries: int = 2,
                 max_concurrent: int = 10, fail_threshold: int = 3, reset_seconds: float = 15.0, queue_seconds: float = 2.0):
        self.name, self.retries, self.queue_seconds = name, retries, queue_seconds
        self.breaker = CircuitBreaker(name, fail_threshold, reset_seconds)
        self._bulkhead = threading.BoundedSemaphore(max_concurrent)
        self._http = httpx.Client(base_url=base_url, timeout=timeout)

    def request(self, method: str, path: str, *, token: str, json: dict | None = None) -> httpx.Response:
        """Returns the response for any status < 500 (4xx are business answers the caller handles).
        Raises Unavailable for network errors, timeouts, 5xx, open breaker or full bulkhead."""
        if not self._bulkhead.acquire(timeout=self.queue_seconds):   # wait briefly for a slot, then give up
            CALLS.labels(self.name, "rejected_bulkhead").inc()
            raise Unavailable(f"bulkhead full for '{self.name}'")
        try:
            self.breaker.before_call()
            last: Exception | None = None
            for attempt in range(self.retries + 1):
                try:
                    resp = self._http.request(method, path, json=json,
                                              headers={"Authorization": f"Bearer {token}"})
                    if resp.status_code >= 500:
                        raise httpx.HTTPStatusError("server error", request=resp.request, response=resp)
                    self.breaker.on_success()
                    CALLS.labels(self.name, "ok").inc()
                    return resp
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    last = exc
                    CALLS.labels(self.name, "error").inc()
                    if attempt < self.retries:
                        time.sleep(0.2 * (2 ** attempt))  # backoff: 0.2s, 0.4s, ...
            self.breaker.on_failure()
            raise Unavailable(f"'{self.name}' unavailable after {self.retries + 1} attempts: {last!r}")
        finally:
            self._bulkhead.release()

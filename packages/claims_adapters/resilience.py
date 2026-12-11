from __future__ import annotations

import random
import threading
import time
from typing import Callable, TypeVar

T = TypeVar("T")


class CircuitOpen(Exception):
    pass


class CircuitBreaker:
    """Opens after `threshold` failures inside `window` seconds; half-opens after `cooldown`."""

    def __init__(self, threshold: int = 5, window: float = 30.0, cooldown: float = 20.0):
        self.threshold, self.window, self.cooldown = threshold, window, cooldown
        self.failures: list[float] = []
        self.opened_at: float | None = None
        self.lock = threading.Lock()

    def before(self) -> None:
        with self.lock:
            if self.opened_at and time.monotonic() - self.opened_at < self.cooldown:
                raise CircuitOpen("circuit open")

    def success(self) -> None:
        with self.lock:
            self.failures.clear()
            self.opened_at = None

    def failure(self) -> None:
        with self.lock:
            now = time.monotonic()
            self.failures = [t for t in self.failures if now - t < self.window] + [now]
            if len(self.failures) >= self.threshold:
                self.opened_at = now


def retry_read(fn: Callable[[], T], *, attempts: int = 3, base: float = 0.3,
               retry_on: tuple[type[Exception], ...] = (Exception,)) -> T:
    """Exponential backoff with full jitter. Use only for idempotent reads."""
    for attempt in range(attempts):
        try:
            return fn()
        except retry_on:
            if attempt == attempts - 1:
                raise
            time.sleep(random.uniform(0, base * (2 ** attempt)))
    raise AssertionError("unreachable")

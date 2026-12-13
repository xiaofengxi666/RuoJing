"""Endpoint-scoped sliding-window circuit breaker.

Clean-room Python implementation inspired by Grok Build's xai-circuit-breaker:
- Three states: closed, open, half_open.
- Sliding time window with minimum sample count and error-rate threshold.
- Stale half-open probe reclamation so a cancelled probe never strands the breaker.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class BreakerConfig:
    window_seconds: float = 60.0
    min_samples: int = 5
    error_rate_threshold: float = 0.5
    open_duration: float = 30.0
    half_open_max_probes: int = 1
    enabled: bool = True


class BreakerOpenError(RuntimeError):
    def __init__(self, key: str, retry_after: float):
        self.key = key
        self.retry_after = max(0.0, retry_after)
        super().__init__(f"endpoint circuit open for {key} ({self.retry_after:.1f}s remaining)")


class CircuitBreaker:
    def __init__(self, key: str, config: BreakerConfig | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.key = key
        self.config = config or BreakerConfig()
        self._clock = clock
        self._lock = threading.Lock()
        self._state = "closed"
        self._opened_at = 0.0
        self._half_open_probes = 0
        self._probe_claimed_at = 0.0
        self._samples: deque[tuple[float, bool]] = deque()
        self._failures = 0

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def _evict(self, now: float) -> None:
        cutoff = now - self.config.window_seconds
        while self._samples and self._samples[0][0] < cutoff:
            _, failed = self._samples.popleft()
            if failed:
                self._failures -= 1

    def error_rate(self) -> float:
        with self._lock:
            self._evict(self._clock())
            return (self._failures / len(self._samples)) if self._samples else 0.0

    def check(self) -> None:
        if not self.config.enabled:
            return
        with self._lock:
            now = self._clock()
            if self._state == "closed":
                return
            if self._state == "open":
                elapsed = now - self._opened_at
                if elapsed < self.config.open_duration:
                    raise BreakerOpenError(self.key, self.config.open_duration - elapsed)
                self._state = "half_open"
                self._half_open_probes = 1
                self._probe_claimed_at = now
                return
            # half_open: allow bounded probes, or reclaim a stranded probe after open_duration.
            max_probes = max(1, self.config.half_open_max_probes)
            if self._half_open_probes < max_probes:
                self._half_open_probes += 1
                self._probe_claimed_at = now
                return
            if now - self._probe_claimed_at >= self.config.open_duration:
                self._half_open_probes = 1
                self._probe_claimed_at = now
                return
            remaining = max(0.0, self.config.open_duration - (now - self._probe_claimed_at))
            raise BreakerOpenError(self.key, remaining)

    def record(self, *, success: bool) -> str:
        if not self.config.enabled:
            return self._state
        with self._lock:
            now = self._clock()
            failed = not success
            if self._state == "closed":
                self._samples.append((now, failed))
                if failed:
                    self._failures += 1
                self._evict(now)
                if (len(self._samples) >= self.config.min_samples
                        and (self._failures / len(self._samples)) >= self.config.error_rate_threshold):
                    self._state = "open"
                    self._opened_at = now
                    self._half_open_probes = 0
            elif self._state == "half_open":
                if failed:
                    self._state = "open"
                    self._opened_at = now
                    self._half_open_probes = 0
                else:
                    self._state = "closed"
                    self._half_open_probes = 0
                    self._samples.clear()
                    self._failures = 0
            else:
                self._samples.append((now, failed))
                if failed:
                    self._failures += 1
                self._evict(now)
            return self._state

    def snapshot(self) -> dict:
        with self._lock:
            now = self._clock()
            self._evict(now)
            total = len(self._samples)
            return {
                "key": self.key,
                "state": self._state,
                "samples": total,
                "failures": self._failures,
                "error_rate": round(self._failures / total, 4) if total else 0.0,
            }


class CircuitBreakerRegistry:
    def __init__(self, config: BreakerConfig | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.config = config or BreakerConfig()
        self._clock = clock
        self._lock = threading.Lock()
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(self, key: str) -> CircuitBreaker:
        with self._lock:
            breaker = self._breakers.get(key)
            if breaker is None:
                breaker = CircuitBreaker(key, self.config, clock=self._clock)
                self._breakers[key] = breaker
            return breaker

    def reset(self) -> None:
        with self._lock:
            self._breakers.clear()

    def snapshots(self) -> dict[str, dict]:
        with self._lock:
            items = list(self._breakers.items())
        return {key: breaker.snapshot() for key, breaker in items}

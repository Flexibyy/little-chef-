"""Common monotonic clock used to synchronise video frames and audio samples."""
from __future__ import annotations

import time


def now() -> float:
    """Monotonic time in seconds (shared by camera, microphone and pipeline)."""
    return time.perf_counter()


class FpsCounter:
    """Exponentially smoothed rate / latency meter."""

    def __init__(self, alpha: float = 0.1):
        self.alpha = alpha
        self._last: float | None = None
        self.fps = 0.0

    def tick(self, t: float | None = None) -> float:
        t = now() if t is None else t
        if self._last is not None:
            dt = t - self._last
            if dt > 0:
                inst = 1.0 / dt
                self.fps = inst if self.fps == 0 else (1 - self.alpha) * self.fps + self.alpha * inst
        self._last = t
        return self.fps


class Smoother:
    def __init__(self, alpha: float = 0.1):
        self.alpha = alpha
        self.value = 0.0
        self._init = False

    def update(self, x: float) -> float:
        if not self._init:
            self.value, self._init = x, True
        else:
            self.value = (1 - self.alpha) * self.value + self.alpha * x
        return self.value

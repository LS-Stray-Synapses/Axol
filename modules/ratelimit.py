"""Slow down password guessing.

Each key ("user:maria", "addr:100.64.1.2") may fail 5 times in 15 minutes for
free. After that, it must wait before trying again: 30 seconds, then 60, 120…,
capped at 15 minutes. A successful login clears the key. (auth.py keeps a second,
looser limiter for client addresses: behind the container's port forwarding many
people can share one address, so it mustn't act like a lock on everyone.) Kept in memory: one
harness process, and a restart only gives a guesser a few more tries.
"""

import time

FREE_FAILURES = 5
WINDOW = 15 * 60
FIRST_DELAY = 30.0
MAX_DELAY = 15 * 60.0


class LoginLimiter:
    def __init__(self, clock=time.time, free: int = FREE_FAILURES):
        self.clock = clock
        self.free = free
        self._failures: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        cutoff = self.clock() - WINDOW
        kept = [t for t in self._failures.get(key, []) if t > cutoff]
        if kept:
            self._failures[key] = kept
        else:
            self._failures.pop(key, None)
        return kept

    def check(self, key: str) -> float:
        """Seconds to wait before this key may try again (0 = go ahead)."""
        recent = self._recent(key)
        extra = len(recent) - self.free
        if extra < 0:
            return 0
        delay = min(MAX_DELAY, FIRST_DELAY * 2**extra)
        return max(0.0, recent[-1] + delay - self.clock())

    def failure(self, key: str) -> None:
        self._failures.setdefault(key, []).append(self.clock())

    def success(self, key: str) -> None:
        self._failures.pop(key, None)

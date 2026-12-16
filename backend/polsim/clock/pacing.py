"""Pacing: the minutes-per-year setting is a target. Early finish -> sleep the remainder; late -> never skip work,
accumulate `behind` and win the time back from later months' slack."""

import asyncio
import time


class Pacer:
    def __init__(self) -> None:
        self.behind = 0.0

    def settle(self, elapsed: float, target: float) -> float:
        """Seconds to sleep after a month that took `elapsed` against a `target` budget."""
        if target <= 0:
            self.behind = 0.0
            return 0.0
        if elapsed >= target:
            self.behind += elapsed - target
            return 0.0
        slack = target - elapsed
        recovered = min(self.behind, slack)
        self.behind -= recovered
        return slack - recovered


class RealClock:
    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float, wake: asyncio.Event) -> None:
        """Sleep, returning early when `wake` is set (pause, speed change)."""
        try:
            await asyncio.wait_for(wake.wait(), timeout=seconds)
        except TimeoutError:
            pass

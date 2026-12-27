"""同一 transport 内按来源共享的异步请求间隔控制。"""

import asyncio
import math
from time import monotonic


class RateLimiter:
    """限制请求开始时间间隔；重试也必须经过此限制器。"""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._next_at: dict[str, float] = {}

    async def wait(self, key: str, interval: float) -> None:
        if not math.isfinite(interval) or interval < 0:
            raise ValueError("请求间隔必须是有限非负数")
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            remaining = self._next_at.get(key, 0.0) - monotonic()
            if remaining > 0:
                await asyncio.sleep(remaining)
            self._next_at[key] = monotonic() + interval

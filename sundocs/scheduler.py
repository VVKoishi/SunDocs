from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from sundocs.engine import RunResult

log = logging.getLogger("sundocs.scheduler")
_UNSET = object()


class Scheduler:
    def __init__(
        self,
        engine,
        poll_interval: float,
        clock: Callable[[], float] = time.monotonic,
        base_delay: float = 5.0,
        max_delay: float = 600.0,
    ):
        self._engine = engine
        self._poll = poll_interval
        self._clock = clock
        self._base = base_delay
        self._max = max_delay
        self._wake = threading.Event()
        self._forced = False
        self._last_head: object = _UNSET
        self._retry_at: float | None = None
        self._failures = 0
        self.last_result: RunResult | None = None

    def trigger(self) -> None:
        self._forced = True
        self._wake.set()

    def next_retry_in(self) -> float | None:
        if self._retry_at is None:
            return None
        return max(0.0, self._retry_at - self._clock())

    def tick(self) -> bool:
        now = self._clock()
        retry_due = self._retry_at is not None and now >= self._retry_at
        try:
            head = self._engine.head()
        except Exception as exc:  # noqa: BLE001 — 任何异常都只算本轮失败，调度线程不能退出
            if self._retry_at is not None and not retry_due and not self._forced:
                return False
            self._forced = False
            self._last_head = _UNSET
            log.exception("读取分支 HEAD 失败")
            self._record(RunResult(error=f"读取分支 HEAD 失败：{type(exc).__name__}: {exc}"))
            return True
        if head == self._last_head and not self._forced and not retry_due:
            return False
        self._forced = False
        self._last_head = head
        try:
            result = self._engine.run()
        except Exception as exc:  # noqa: BLE001 — 任何异常都只算本轮失败，调度线程不能退出
            log.exception("同步异常")
            result = RunResult(revision=head, error=f"{type(exc).__name__}: {exc}")
        self._record(result)
        return True

    def _record(self, result: RunResult) -> None:
        self.last_result = result
        if result.ok:
            self._failures = 0
            self._retry_at = None
            log.info("同步完成：%s", result.summary())
        else:
            self._failures += 1
            delay = min(self._base * 2 ** (self._failures - 1), self._max)
            self._retry_at = self._clock() + delay
            log.warning("同步未完全成功，%.0f 秒后重试：%s", delay, result.summary())

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — 调度线程只能经由 stop 退出
                log.exception("调度循环异常")
            self._wake.wait(self._poll)
            self._wake.clear()

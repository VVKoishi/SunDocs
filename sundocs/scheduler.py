from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Callable

from sundocs.engine import RunResult

log = logging.getLogger("sundocs.scheduler")
_UNSET = object()


def seconds_until_local_midnight(now: datetime) -> float:
    """距离 now 所在时区下一次 0 点的秒数。now 不带时区时按本机本地时间理解。"""
    local = now.astimezone() if now.tzinfo is None else now
    upcoming = datetime.combine(local.date() + timedelta(days=1), datetime.min.time()).replace(tzinfo=local.tzinfo)
    return max(0.0, upcoming.timestamp() - local.timestamp())


class Scheduler:
    def __init__(
        self,
        engine,
        poll_interval: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] | None = None,
        base_delay: float = 5.0,
        max_delay: float = 600.0,
    ):
        self._engine = engine
        self._poll = poll_interval
        self._clock = clock
        self._wall = wall_clock or (lambda: datetime.now().astimezone())
        self._base = base_delay
        self._max = max_delay
        self._wake = threading.Event()
        self._forced = False
        self._last_head: object = _UNSET
        self._retry_at: float | None = None
        self._failures = 0
        self.last_result: RunResult | None = None
        # 供 sundocs sync 等待这一次同步跑完：记录已完成的轮次，并在跑完后唤醒等待者。
        self._done = threading.Condition()
        self._runs = 0
        self._running = False

    def trigger(self) -> int:
        """请求立刻同步一次，返回「这次请求对应第几轮完成」的编号，供 wait_for_run 使用。"""
        self._forced = True
        self._wake.set()
        with self._done:
            # 已经有一轮在跑时，那一轮可能没看到最新的文件改动，所以要等下一轮。
            return self._runs + (2 if self._running else 1)

    def wait_for_run(self, target: int, timeout: float | None = None) -> RunResult | None:
        """等到第 target 轮同步结束。超时返回 None（同步仍在后台继续）。"""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._done:
            while self._runs < target:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return None
                self._done.wait(remaining)
            return self.last_result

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
            log.exception("读取文档目录失败")
            self._record(RunResult(error=f"读取文档目录失败：{type(exc).__name__}: {exc}"))
            return True
        if head == self._last_head and not self._forced and not retry_due:
            return False
        self._forced = False
        self._last_head = head
        with self._done:
            self._running = True
        try:
            result = self._engine.run()
        except Exception as exc:  # noqa: BLE001 — 任何异常都只算本轮失败，调度线程不能退出
            log.exception("同步异常")
            result = RunResult(revision=head, error=f"{type(exc).__name__}: {exc}")
        finally:
            with self._done:
                self._running = False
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
        with self._done:
            self._runs += 1
            self._done.notify_all()

    def next_scheduled_in(self) -> float:
        if self._poll is not None:
            return self._poll
        return seconds_until_local_midnight(self._wall())

    def sleep_for(self) -> float:
        retry = self.next_retry_in()
        scheduled = self.next_scheduled_in()
        if retry is None:
            return scheduled
        return min(scheduled, retry)

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — 调度线程只能经由 stop 退出
                log.exception("调度循环异常")
            self._wake.wait(self.sleep_for())
            self._wake.clear()

import threading
import time
from datetime import datetime, timedelta, timezone

from sundocs.engine import RunResult
from sundocs.scheduler import Scheduler, seconds_until_local_midnight


class FakeEngine:
    def __init__(self):
        self.head_value = "a"
        self.head_error = None
        self.ok = True
        self.raise_error = None
        self.runs = 0

    def head(self):
        if self.head_error:
            raise self.head_error
        return self.head_value

    def run(self):
        self.runs += 1
        if self.raise_error:
            raise self.raise_error
        return RunResult(revision=self.head_value, error=None if self.ok else "boom")


def make():
    now = [0.0]
    engine = FakeEngine()
    return engine, now, Scheduler(engine, poll_interval=2, clock=lambda: now[0])


def test_runs_once_per_new_head():
    engine, _, sched = make()
    assert sched.tick() is True
    assert sched.tick() is False
    engine.head_value = "b"
    assert sched.tick() is True
    assert engine.runs == 2


def test_failure_retries_with_exponential_backoff_then_resets():
    engine, now, sched = make()
    engine.ok = False
    sched.tick()
    assert sched.next_retry_in() == 5.0
    now[0] = 4.9
    assert sched.tick() is False
    now[0] = 5.0
    assert sched.tick() is True
    assert sched.next_retry_in() == 10.0
    engine.ok = True
    now[0] = 15.0
    assert sched.tick() is True
    assert sched.next_retry_in() is None
    assert sched.tick() is False


def test_backoff_is_capped():
    engine, now, sched = make()
    engine.ok = False
    for _ in range(12):
        now[0] += 1000
        sched.tick()
    assert sched.next_retry_in() == 600.0


def test_trigger_forces_run():
    engine, _, sched = make()
    sched.tick()
    sched.trigger()
    assert sched.tick() is True
    assert engine.runs == 2


def test_exception_is_recorded_as_failure():
    engine, _, sched = make()
    engine.raise_error = RuntimeError("git 不见了")
    assert sched.tick() is True
    assert not sched.last_result.ok
    assert "git 不见了" in sched.last_result.error


def test_head_exception_is_failure_with_backoff():
    engine, now, sched = make()
    engine.head_error = OSError("找不到 git")
    assert sched.tick() is True
    assert not sched.last_result.ok
    assert "找不到 git" in sched.last_result.error
    assert sched.next_retry_in() == 5.0
    now[0] = 4.9
    assert sched.tick() is False
    now[0] = 5.0
    assert sched.tick() is True
    assert sched.next_retry_in() == 10.0
    engine.head_error = None
    now[0] = 15.0
    assert sched.tick() is True
    assert engine.runs == 1 and sched.last_result.ok
    assert sched.next_retry_in() is None


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_seconds_until_local_midnight():
    tz = timezone(timedelta(hours=8))
    assert seconds_until_local_midnight(datetime(2026, 10, 26, 16, 40, tzinfo=tz)) == 7 * 3600 + 20 * 60
    assert seconds_until_local_midnight(datetime(2026, 10, 27, 0, 0, tzinfo=tz)) == 86400
    assert seconds_until_local_midnight(datetime(2026, 10, 26, 23, 59, 30, tzinfo=tz)) == 30


def test_default_schedule_waits_until_local_midnight():
    tz = timezone(timedelta(hours=8))
    now = datetime(2026, 10, 26, 16, 40, tzinfo=tz)
    engine = FakeEngine()
    sched = Scheduler(engine, wall_clock=lambda: now)
    assert sched.next_scheduled_in() == 7 * 3600 + 20 * 60
    assert sched.sleep_for() == 7 * 3600 + 20 * 60
    engine.ok = False
    sched.tick()
    assert sched.sleep_for() == 5.0


def test_long_interval_still_retries_promptly():
    now = [0.0]
    engine = FakeEngine()
    engine.ok = False
    sched = Scheduler(engine, poll_interval=86400, clock=lambda: now[0])
    sched.tick()
    assert sched.sleep_for() == 5.0


def test_run_forever_wakes_on_trigger_and_stops():
    engine = FakeEngine()
    sched = Scheduler(engine, poll_interval=60)
    stop = threading.Event()
    thread = threading.Thread(target=sched.run_forever, args=(stop,), daemon=True)
    thread.start()
    wait_until(lambda: engine.runs == 1)
    sched.trigger()
    wait_until(lambda: engine.runs == 2)
    stop.set()
    sched.trigger()
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_trigger_ticket_waits_for_that_run():
    engine, _, sched = make()
    ticket = sched.trigger()
    sched.tick()
    result = sched.wait_for_run(ticket, timeout=1)
    assert result is not None and result.ok


def test_wait_for_run_times_out_without_a_run():
    _, _, sched = make()
    ticket = sched.trigger()
    assert sched.wait_for_run(ticket, timeout=0.05) is None


def test_trigger_while_running_waits_for_the_next_round():
    engine, _, sched = make()
    sched.tick()  # 第一轮完成，_runs 变成 1
    ticket = sched.trigger()
    assert ticket == 2
    sched.tick()
    assert sched.wait_for_run(ticket, timeout=1) is not None


def test_run_counter_advances_on_failure_too():
    engine, _, sched = make()
    engine.ok = False
    ticket = sched.trigger()
    sched.tick()
    result = sched.wait_for_run(ticket, timeout=1)
    assert result is not None and not result.ok

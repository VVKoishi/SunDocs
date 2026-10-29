import threading
import time

import sys

from sundocs.lifecycle import ConsoleGuard, Lifecycle, describe_context, sample_processes


def test_events_are_appended_with_timestamps(tmp_path):
    life = Lifecycle(tmp_path / "logs")
    life.event("启动")
    life.event("退出")
    lines = life.log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and lines[0].endswith("启动") and lines[1].endswith("退出")
    assert lines[0][4] == "-" and lines[0][13] == ":"


def test_previous_run_without_any_record(tmp_path):
    assert "没有找到" in Lifecycle(tmp_path).describe_previous_run()


def test_previous_run_that_exited_by_itself_reports_the_reason(tmp_path):
    life = Lifecycle(tmp_path)
    life.write_heartbeat("running")
    life.record_exit("收到 CTRL_CLOSE_EVENT，正常关闭")
    text = Lifecycle(tmp_path).describe_previous_run()
    assert "自行退出" in text and "CTRL_CLOSE_EVENT" in text
    assert "退出（PID" in life.log_file.read_text(encoding="utf-8")


def test_previous_run_without_exit_record_is_reported_as_killed_from_outside(tmp_path):
    life = Lifecycle(tmp_path)
    life.write_heartbeat("running", pid=4321)
    beat = life.read_heartbeat()
    text = life.describe_previous_run(now=beat["time"] + 600)
    assert "PID 4321" in text and "10.0 分钟前" in text and "外部强制结束" in text


def test_killed_run_is_reported_without_memory_noise(tmp_path):
    life = Lifecycle(tmp_path)
    life.write_heartbeat("running", pid=4321)
    text = life.describe_previous_run(now=life.read_heartbeat()["time"] + 60)
    assert "本进程" not in text and "MB" not in text
    assert "外部强制结束" in text


def test_heartbeat_does_not_record_memory(tmp_path):
    life = Lifecycle(tmp_path)
    life.write_heartbeat("running", processes={"names": ["a.exe"]})
    beat = life.read_heartbeat()
    assert "memory" not in beat
    assert beat["processes"] == {"names": ["a.exe"]}


def test_killed_run_includes_the_process_snapshot(tmp_path):
    life = Lifecycle(tmp_path)
    life.write_heartbeat(
        "running",
        pid=1,
        processes={"names": ["SGuardSvc64.exe", "UnrealEditor.exe"]},
    )
    text = life.previous_processes_note()
    assert text is not None
    assert "SGuardSvc64.exe" in text and "正在运行的进程" in text
    assert "MB" not in text
    life.record_exit("正常停止")
    assert life.previous_processes_note() is None


def test_sample_processes_lists_running_executables():
    sample = sample_processes()
    if sys.platform != "win32":
        assert sample == {}
        return
    assert "python" in ",".join(sample["names"]).casefold()
    assert "top" not in sample


def test_corrupt_heartbeat_is_treated_as_missing(tmp_path):
    life = Lifecycle(tmp_path)
    life.heartbeat_file.write_text("{坏的", encoding="utf-8")
    assert life.read_heartbeat() is None
    assert "没有找到" in life.describe_previous_run()


def test_heartbeat_thread_refreshes_until_stopped(tmp_path):
    life = Lifecycle(tmp_path)
    stop = threading.Event()
    thread = life.start_heartbeat(stop, interval=0.05)

    def latest() -> float:
        for _ in range(50):  # 写入是"先写临时文件再替换"，替换的瞬间 Windows 上可能暂时读不到
            beat = life.read_heartbeat()
            if beat is not None:
                return beat["time"]
            time.sleep(0.01)
        raise AssertionError("读不到心跳文件")

    first = latest()
    time.sleep(0.25)
    assert latest() > first
    stop.set()
    thread.join(timeout=2)
    assert not thread.is_alive()


def test_console_guard_ignores_ctrl_c_and_break_in_background_and_logs_them(tmp_path):
    life = Lifecycle(tmp_path)
    guard = ConsoleGuard(life, background=True)
    assert guard.handle(0) is True and guard.handle(1) is True
    assert guard.handle(2) is False  # 关闭控制台：按默认方式退出
    text = life.log_file.read_text(encoding="utf-8")
    assert "CTRL_C_EVENT：已忽略" in text and "CTRL_BREAK_EVENT：已忽略" in text and "CTRL_CLOSE_EVENT：按默认方式处理" in text
    assert guard.last_event == "CTRL_CLOSE_EVENT"


def test_console_guard_does_not_ignore_in_foreground(tmp_path):
    guard = ConsoleGuard(Lifecycle(tmp_path), background=False)
    assert guard.handle(0) is False


def test_context_description_mentions_pids():
    text = describe_context()
    assert "PID" in text and "父进程" in text

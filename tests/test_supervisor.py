import threading

from sundocs.supervisor import ProcessSpec, Supervisor


class FakeProc:
    counter = 100

    def __init__(self):
        FakeProc.counter += 1
        self.pid = FakeProc.counter
        self.code = None

    def poll(self):
        return self.code


def make(tmp_path):
    procs, killed, now = [], [], [0.0]

    def popen(argv, **kwargs):
        proc = FakeProc()
        procs.append(proc)
        return proc

    sup = Supervisor(
        [ProcessSpec("mint", ["mint", "dev"], tmp_path / "publish")],
        tmp_path / "logs", popen=popen, clock=lambda: now[0], killer=killed.append,
    )
    return sup, procs, killed, now


def test_restart_with_backoff_and_status(tmp_path):
    sup, procs, _, now = make(tmp_path)
    sup.start_all()
    assert len(procs) == 1 and (tmp_path / "publish").is_dir()
    (tmp_path / "logs" / "mint.log").write_text("最后一行错误\n", encoding="utf-8")
    procs[0].code = 1
    sup.poll_once()
    assert len(procs) == 1
    status = sup.status()["mint"]
    assert status["running"] is False and status["last_exit"] == 1
    assert "最后一行错误" in status["log_tail"]
    now[0] = 2.0
    sup.poll_once()
    assert len(procs) == 2
    assert sup.status()["mint"]["restarts"] == 1 and sup.status()["mint"]["running"] is True
    procs[1].code = 1
    sup.poll_once()
    now[0] = 5.9
    sup.poll_once()
    assert len(procs) == 2
    now[0] = 6.0
    sup.poll_once()
    assert len(procs) == 3


def test_log_tail_reads_only_the_end(tmp_path):
    sup, procs, _, _ = make(tmp_path)
    sup.start_all()
    (tmp_path / "logs" / "mint.log").write_bytes(b"x" * 10000 + "结尾错误".encode("utf-8"))
    procs[0].code = 1
    sup.poll_once()
    tail = sup.status()["mint"]["log_tail"]
    assert tail.endswith("结尾错误") and len(tail.encode("utf-8")) <= 2000


def test_status_waits_for_poll_lock(tmp_path):
    sup, _, _, _ = make(tmp_path)
    sup.start_all()
    done = threading.Event()
    with sup._lock:
        worker = threading.Thread(target=lambda: (sup.status(), done.set()))
        worker.start()
        assert not done.wait(0.2)
    worker.join(timeout=5)
    assert done.is_set()


def test_stop_all_kills_running(tmp_path):
    sup, procs, killed, _ = make(tmp_path)
    sup.start_all()
    sup.stop_all()
    assert killed == [procs[0].pid]


def test_no_restart_after_stop_all(tmp_path):
    sup, procs, killed, now = make(tmp_path)
    sup.start_all()
    procs[0].code = 1
    sup.poll_once()
    sup.stop_all()
    now[0] = 10.0
    sup.poll_once()
    assert len(procs) == 1
    assert killed == []


def test_restart_oserror_is_recorded_and_retried(tmp_path):
    procs, now, fail = [], [0.0], [False]

    def popen(argv, **kwargs):
        if fail[0]:
            raise FileNotFoundError(2, "系统找不到指定的文件。")
        proc = FakeProc()
        procs.append(proc)
        return proc

    sup = Supervisor(
        [ProcessSpec("mint", ["mint", "dev"], tmp_path / "publish")],
        tmp_path / "logs", popen=popen, clock=lambda: now[0], killer=lambda pid: None,
    )
    sup.start_all()
    procs[0].code = 1
    sup.poll_once()
    fail[0] = True
    now[0] = 2.0
    sup.poll_once()
    status = sup.status()["mint"]
    assert status["running"] is False
    assert "启动失败" in status["error"]
    fail[0] = False
    now[0] = 5.9
    sup.poll_once()
    assert len(procs) == 1
    now[0] = 6.0
    sup.poll_once()
    assert len(procs) == 2
    status = sup.status()["mint"]
    assert status["running"] is True and status["error"] == ""


def test_restart_kills_child_and_respawns_after_a_short_delay(tmp_path):
    sup, procs, killed, now = make(tmp_path)
    sup.start_all()
    sup.restart("mint")
    assert killed == [procs[0].pid]
    assert sup.status()["mint"]["running"] is False
    sup.poll_once()
    assert len(procs) == 1
    now[0] = 1.0
    sup.poll_once()
    assert len(procs) == 2
    assert sup.status()["mint"]["running"] is True


def test_restart_ignores_unknown_names_and_stopped_supervisor(tmp_path):
    sup, procs, killed, now = make(tmp_path)
    sup.start_all()
    sup.restart("nope")
    assert killed == []
    sup.stop_all()
    killed.clear()
    sup.restart("mint")
    now[0] = 5.0
    sup.poll_once()
    assert killed == [] and len(procs) == 1


def test_children_are_started_without_a_console_window(tmp_path):
    seen = []

    def popen(argv, **kwargs):
        seen.append(kwargs)
        return FakeProc()

    sup = Supervisor([ProcessSpec("caddy", ["caddy"], tmp_path / "d")], tmp_path / "logs", popen=popen)
    sup.start_all()
    flags = seen[0]["creationflags"]
    assert flags & 0x08000000  # CREATE_NO_WINDOW：后台运行时不能弹出控制台窗口
    assert flags & 0x00000200  # CREATE_NEW_PROCESS_GROUP


def test_kill_tree_runs_taskkill_without_a_console_window(monkeypatch):
    import subprocess

    from sundocs.supervisor import kill_tree

    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"], seen["flags"] = argv, kwargs.get("creationflags", 0)
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    kill_tree(123)
    assert seen["argv"][:2] == ["taskkill", "/PID"] and seen["flags"] & 0x08000000

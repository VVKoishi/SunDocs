import json
import os
import subprocess
import time
from pathlib import Path

from helpers import make_settings

import sundocs.cli as cli
from sundocs.lifecycle import Lifecycle


def make(tmp_path, docs_repo):
    settings = make_settings(tmp_path, docs_repo.path)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    return settings, Lifecycle(settings.log_dir)


def write_pid(settings, pid=None):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    pid = pid or os.getpid()
    (settings.data_dir / "sundocs.pid").write_text(
        json.dumps({"pid": pid, "created": cli._process_created(pid)}), encoding="utf-8"
    )


class Recorder:
    def __init__(self, healthy=True):
        self.healthy = healthy
        self.spawned = 0
        self.orphans_killed = 0
        self.killed_pids = []

    def is_healthy(self, settings):
        return self.healthy

    def spawn(self, settings):
        self.spawned += 1
        return True

    def kill_orphans(self, settings):
        self.orphans_killed += 1

    def kill_tree(self, pid):
        self.killed_pids.append(pid)


def run(settings, rec):
    return cli.ensure(
        settings, is_healthy=rec.is_healthy, spawn=rec.spawn, kill_orphans=rec.kill_orphans, killer=rec.kill_tree
    )


def test_running_and_healthy_does_nothing_and_logs_nothing(tmp_path, docs_repo):
    settings, life = make(tmp_path, docs_repo)
    write_pid(settings)
    rec = Recorder(healthy=True)
    assert run(settings, rec) == 0
    assert rec.spawned == 0 and not life.log_file.exists()


def test_not_running_starts_it_and_records_why_the_previous_run_ended(tmp_path, docs_repo):
    settings, life = make(tmp_path, docs_repo)
    life.write_heartbeat("running", pid=999999)
    (settings.data_dir / "sundocs.pid").write_text('{"pid": 999999, "created": 1}', encoding="utf-8")
    rec = Recorder()
    assert run(settings, rec) == 0
    assert rec.spawned == 1 and rec.orphans_killed == 1
    text = life.log_file.read_text(encoding="utf-8")
    assert "没有在运行" in text and "外部强制结束" in text and "PID 999999" in text and "已重新启动" in text
    assert not (settings.data_dir / "sundocs.pid").exists()  # 过期的 pid 文件已清理


def test_previous_run_that_recorded_an_exit_reason_is_quoted(tmp_path, docs_repo):
    settings, life = make(tmp_path, docs_repo)
    life.write_heartbeat("running")
    life.record_exit("收到 CTRL_CLOSE_EVENT")
    run(settings, Recorder())
    assert "自行退出" in life.log_file.read_text(encoding="utf-8")
    assert "CTRL_CLOSE_EVENT" in life.log_file.read_text(encoding="utf-8")


def test_alive_but_unresponsive_with_fresh_heartbeat_is_left_alone(tmp_path, docs_repo):
    settings, life = make(tmp_path, docs_repo)
    write_pid(settings)
    life.write_heartbeat("running")
    rec = Recorder(healthy=False)
    assert run(settings, rec) == 0
    assert rec.spawned == 0 and rec.killed_pids == []


def test_alive_but_frozen_is_killed_and_restarted(tmp_path, docs_repo):
    settings, life = make(tmp_path, docs_repo)
    write_pid(settings)
    life.write_heartbeat("running")
    beat = life.read_heartbeat()
    beat["time"] = time.time() - 600
    life.heartbeat_file.write_text(json.dumps(beat), encoding="utf-8")
    rec = Recorder(healthy=False)
    assert run(settings, rec) == 0
    assert rec.killed_pids == [os.getpid()] and rec.spawned == 1
    assert "没有响应" in life.log_file.read_text(encoding="utf-8")


def test_spawn_failure_is_reported_with_a_nonzero_exit_code(tmp_path, docs_repo):
    settings, life = make(tmp_path, docs_repo)
    rec = Recorder()
    rec.spawn = lambda s: False
    assert run(settings, rec) == 1
    assert "启动失败" in life.log_file.read_text(encoding="utf-8")


def test_install_task_registers_the_service_itself_as_a_task_and_starts_it(tmp_path, docs_repo):
    settings, _ = make(tmp_path, docs_repo)
    calls, xml = [], {}

    def runner(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["schtasks", "/Create"]:
            xml["text"] = Path(argv[argv.index("/XML") + 1]).read_bytes().decode("utf-16")
        return subprocess.CompletedProcess(argv, 0, "", "")

    assert cli.install_task(settings, runner=runner) == 0
    create = calls[0]
    assert create[:2] == ["schtasks", "/Create"] and "/F" in create
    assert create[create.index("/TN") + 1] == cli.TASK_NAME
    text = xml["text"]
    assert "<Command>" in text and "sundocs-service" in text.lower()
    assert f'--project-dir "{settings.project_dir}" ensure' in text.replace("&quot;", '"')
    assert "start --background" not in text
    assert f"<WorkingDirectory>{settings.project_dir}</WorkingDirectory>" in text
    assert "<Interval>PT5M</Interval>" in text  # 每 5 分钟检查：没在运行就启动
    assert "<LogonTrigger>" in text  # 登录时也启动
    assert "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>" in text  # 已在运行时不重复启动
    assert "<ExecutionTimeLimit>PT2M</ExecutionTimeLimit>" in text  # 只限制这次检查，服务进程不在任务里
    assert "<StopOnIdleEnd>false</StopOnIdleEnd>" in text  # 离开空闲时不要把任务（以及以前挂在任务上的服务）停掉
    assert "<AllowHardTerminate>false</AllowHardTerminate>" in text
    assert "<Hidden>true</Hidden>" in text and "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>" in text
    assert calls[1][:2] == ["schtasks", "/Run"]


def test_task_xml_escapes_paths_with_special_characters(tmp_path):
    from sundocs.cli import task_xml

    text = task_xml(Path(r"C:\Py & Co\sundocs-service.exe"), Path(r"D:\a<b>\proj"))
    assert "Py &amp; Co" in text and "a&lt;b&gt;" in text
    import xml.etree.ElementTree as ET

    ET.fromstring(text.split("?>", 1)[1])  # 是合法的 XML


def test_service_exe_is_a_renamed_copy_of_pythonw(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    real = base / "pythonw.exe"
    real.write_bytes(b"real-interpreter")
    scripts = tmp_path / "venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "pythonw.exe").write_bytes(b"launcher-shim")
    monkeypatch.setattr(cli.sys, "executable", str(scripts / "python.exe"))
    monkeypatch.setattr(cli.sys, "base_prefix", str(base))

    alias = scripts / cli.SERVICE_EXE_NAME
    assert cli.ensure_service_exe() == alias
    # 复制 base 解释器而不是 venv 的启动器，否则进程名会变回 pythonw
    assert alias.read_bytes() == b"real-interpreter"


def test_service_exe_falls_back_to_venv_pythonw_without_base(tmp_path, monkeypatch):
    scripts = tmp_path / "venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "pythonw.exe").write_bytes(b"launcher-shim")
    monkeypatch.setattr(cli.sys, "executable", str(scripts / "python.exe"))
    monkeypatch.setattr(cli.sys, "base_prefix", str(tmp_path / "missing-base"))
    alias = scripts / cli.SERVICE_EXE_NAME
    assert cli.ensure_service_exe() == alias
    assert alias.read_bytes() == b"launcher-shim"


def test_service_exe_falls_back_when_copy_fails(tmp_path, monkeypatch):
    fake_pythonw = tmp_path / "pythonw.exe"
    fake_pythonw.write_bytes(b"stub")
    monkeypatch.setattr(cli.sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.setattr(cli.sys, "base_prefix", str(tmp_path))
    monkeypatch.setattr(cli.shutil, "copyfile", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    assert cli.ensure_service_exe() == fake_pythonw


def test_service_exe_without_pythonw_uses_current_interpreter(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.setattr(cli.sys, "base_prefix", str(tmp_path))
    assert cli.ensure_service_exe() == tmp_path / "python.exe"


def test_install_task_reports_failure(tmp_path, docs_repo, capsys):
    settings, _ = make(tmp_path, docs_repo)
    runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "拒绝访问")
    assert cli.install_task(settings, runner=runner) == 1
    assert "拒绝访问" in capsys.readouterr().out


def test_uninstall_task(tmp_path, docs_repo):
    settings, _ = make(tmp_path, docs_repo)
    calls = []
    runner = lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "", "")
    assert cli.uninstall_task(settings, runner=runner) == 0
    assert calls[0][:2] == ["schtasks", "/Delete"] and cli.TASK_NAME in calls[0]


def test_start_clears_orphaned_children_of_a_previous_run_before_launching_its_own(tmp_path, docs_repo, monkeypatch):
    """上一次运行被强制结束时，它拉起的 Caddy / mint 会变成孤儿并占着端口，新实例的 Caddy 绑不上 80。"""
    docs_repo.write("index.mdx", "# Home")
    docs_repo.commit()
    order = []

    class StubSupervisor:
        def __init__(self, specs, log_dir):
            pass

        def start_all(self):
            order.append("supervisor.start_all")
            raise FileNotFoundError(2, "stop here")

        def stop_all(self):
            pass

    monkeypatch.setattr(cli, "Supervisor", StubSupervisor)
    monkeypatch.setattr(cli, "_kill_orphans", lambda settings: order.append("kill_orphans"))
    monkeypatch.setattr(cli.logging, "basicConfig", lambda **kwargs: None)
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.start(settings) == 1
    assert order == ["kill_orphans", "supervisor.start_all"]


def test_kill_orphans_does_nothing_when_there_is_no_bin_directory(tmp_path, docs_repo, monkeypatch):
    settings = make_settings(tmp_path, docs_repo.path)
    called = []
    monkeypatch.setattr(cli, "_powershell", lambda *a, **k: called.append(a))
    cli._kill_orphans(settings)
    assert called == []

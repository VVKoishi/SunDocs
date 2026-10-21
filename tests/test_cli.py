import json
import os

from helpers import make_settings

import sundocs.cli as cli
from sundocs.cli import build_runtime, check


def test_build_runtime_wires_optional_clients(tmp_path, docs_repo):
    docs_repo.write("index.mdx", "# Home")
    docs_repo.commit()
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    bare = build_runtime(make_settings(tmp_path / "a", docs_repo.path))
    assert bare.chat is None and bare.feishu is None and bare.index.mode == "keyword"
    full = build_runtime(
        make_settings(
            tmp_path / "b", docs_repo.path,
            LLM_API_BASE="http://llm", LLM_API_KEY="k", LLM_MODEL="chat", EMBEDDING_MODEL="emb",
            FEISHU_ENABLED="true", FEISHU_ROOT_NODE_TOKEN="root",
        )
    )
    assert full.chat is not None and full.feishu is not None and full.index.mode == "hybrid"


def test_check_reports_missing_branch_and_binaries(tmp_path, docs_repo, capsys):
    docs_repo.write("index.mdx", "# Home")
    docs_repo.commit()
    code = check(make_settings(tmp_path, docs_repo.path, SUNDOCS_BRANCH="release"))
    out = capsys.readouterr().out
    assert code == 1
    assert "找不到分支 release" in out
    assert "caddy.exe" in out and "mint.cmd" in out
    assert "问答不可用" in out


def test_start_reports_missing_executable_without_traceback(tmp_path, docs_repo, capsys, monkeypatch):
    docs_repo.write("index.mdx", "# Home")
    docs_repo.commit()
    stopped = []

    class FailingSupervisor:
        def __init__(self, specs, log_dir):
            pass

        def start_all(self):
            raise FileNotFoundError(2, "系统找不到指定的文件。")

        def stop_all(self):
            stopped.append(True)

    monkeypatch.setattr(cli, "Supervisor", FailingSupervisor)
    monkeypatch.setattr(cli.logging, "basicConfig", lambda **kwargs: None)
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.start(settings) == 1
    out = capsys.readouterr().out
    assert "sundocs check" in out
    assert stopped == [True]
    assert not (settings.data_dir / "sundocs.pid").exists()


def _write_record(settings, record):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = settings.data_dir / "sundocs.pid"
    pid_file.write_text(json.dumps(record), encoding="utf-8")
    return pid_file


def test_is_our_process_requires_matching_creation_time():
    created = cli._process_created(os.getpid())
    assert created is not None
    assert cli._is_our_process({"pid": os.getpid(), "created": created})
    assert not cli._is_our_process({"pid": os.getpid(), "created": created + 1})
    assert not cli._is_our_process({"pid": "x"})
    assert not cli._is_our_process(None)


def test_stop_with_stale_pid_file_cleans_up_without_killing(tmp_path, docs_repo, capsys, monkeypatch):
    killed = []
    monkeypatch.setattr(cli, "kill_tree", killed.append)
    settings = make_settings(tmp_path, docs_repo.path)
    created = cli._process_created(os.getpid())
    pid_file = _write_record(settings, {"pid": os.getpid(), "created": created - 1})
    assert cli.stop(settings) == 0
    assert killed == []
    assert not pid_file.exists()
    assert "已清理过期的 pid 文件" in capsys.readouterr().out


def test_stop_with_legacy_plain_pid_file_is_treated_as_stale(tmp_path, docs_repo, monkeypatch):
    killed = []
    monkeypatch.setattr(cli, "kill_tree", killed.append)
    settings = make_settings(tmp_path, docs_repo.path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = settings.data_dir / "sundocs.pid"
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    assert cli.stop(settings) == 0
    assert killed == [] and not pid_file.exists()


def test_stop_kills_live_record(tmp_path, docs_repo, monkeypatch):
    killed = []
    monkeypatch.setattr(cli, "kill_tree", killed.append)
    settings = make_settings(tmp_path, docs_repo.path)
    pid_file = _write_record(settings, {"pid": os.getpid(), "created": cli._process_created(os.getpid())})
    assert cli.stop(settings) == 0
    assert killed == [os.getpid()]
    assert not pid_file.exists()


def test_restart_stops_then_spawns_in_background(tmp_path, docs_repo, capsys, monkeypatch):
    order = []
    monkeypatch.setattr(cli, "stop", lambda settings: order.append("stop") or 0)
    monkeypatch.setattr(cli, "_kill_orphans", lambda settings: order.append("orphans"))
    monkeypatch.setattr(cli, "_spawn_background", lambda settings: order.append("spawn") or True)
    assert cli.restart(make_settings(tmp_path, docs_repo.path)) == 0
    assert order == ["stop", "orphans", "spawn"]
    assert "已在后台重新启动 sundocs" in capsys.readouterr().out


def test_restart_reports_spawn_failure(tmp_path, docs_repo, capsys, monkeypatch):
    monkeypatch.setattr(cli, "stop", lambda settings: 0)
    monkeypatch.setattr(cli, "_kill_orphans", lambda settings: None)
    monkeypatch.setattr(cli, "_spawn_background", lambda settings: False)
    assert cli.restart(make_settings(tmp_path, docs_repo.path)) == 1
    assert "重新启动失败" in capsys.readouterr().out


def test_start_refuses_when_already_running(tmp_path, docs_repo, capsys):
    settings = make_settings(tmp_path, docs_repo.path)
    record = {"pid": os.getpid(), "created": cli._process_created(os.getpid())}
    pid_file = _write_record(settings, record)
    assert cli.start(settings) == 1
    assert f"sundocs 已在运行（PID {os.getpid()}）" in capsys.readouterr().out
    assert json.loads(pid_file.read_text(encoding="utf-8")) == record


def test_start_rewrites_navigation_when_publish_dir_already_checked_out(tmp_path, docs_repo, monkeypatch):
    docs_repo.write("docs.json", '{"navigation": {"groups": []}, "sundocs": {"tabs": ["guides"]}}')
    docs_repo.write("guides/a.mdx", "# A")
    head = docs_repo.commit()
    settings = make_settings(tmp_path, docs_repo.path)
    cli.build_runtime(settings).repo.checkout_worktree(settings.publish_dir, head)  # 升级前发布的目录：未改写导航

    class FailingSupervisor:
        def __init__(self, specs, log_dir):
            pass

        def start_all(self):
            raise FileNotFoundError(2, "x")

        def stop_all(self):
            pass

    monkeypatch.setattr(cli, "Supervisor", FailingSupervisor)
    monkeypatch.setattr(cli.logging, "basicConfig", lambda **kwargs: None)
    cli.start(settings)
    data = json.loads((settings.publish_dir / "docs.json").read_text(encoding="utf-8"))
    assert "sundocs" not in data
    assert data["navigation"]["tabs"][0]["tab"] == "guides"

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


def test_check_reports_missing_directory_and_binaries(tmp_path, capsys):
    code = check(make_settings(tmp_path, tmp_path / "missing-docs"))
    out = capsys.readouterr().out
    assert code == 1
    assert "文档目录不存在" in out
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


def test_start_rewrites_navigation_from_the_document_directory(tmp_path, docs_repo, monkeypatch):
    docs_repo.write("docs.json", '{"navigation": {"groups": []}, "sundocs": {"tabs": ["guides"]}}')
    docs_repo.write("guides/a.mdx", "# A")
    settings = make_settings(tmp_path, docs_repo.path)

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


def test_discover_project_dir_walks_up_from_cwd(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    (project / "nested").mkdir(parents=True)
    (project / "sundocs.env").write_text("SUNDOCS_REPO_PATH=docs\n", encoding="utf-8")
    monkeypatch.chdir(project / "nested")
    assert cli.discover_project_dir() == project.resolve()


def test_discover_project_dir_prefers_explicit_path(tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(cli, "read_remembered_project", lambda: None)
    assert cli.discover_project_dir(str(other)) == other.resolve()


def test_discover_project_dir_falls_back_to_remembered_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    remembered = tmp_path / "remembered"
    monkeypatch.setattr(cli, "read_remembered_project", lambda: remembered)
    assert cli.discover_project_dir() == remembered


def test_discover_project_dir_returns_none_when_nothing_found(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "read_remembered_project", lambda: None)
    assert cli.discover_project_dir() is None


def test_use_remembers_project_and_rejects_missing_env(tmp_path, monkeypatch, capsys):
    store = tmp_path / "store" / "project"
    monkeypatch.setattr(cli, "remember_file", lambda: store)
    project = tmp_path / "proj"
    project.mkdir()
    assert cli.use(project) == 2
    assert "sundocs use" in capsys.readouterr().out
    (project / "sundocs.env").write_text("SUNDOCS_REPO_PATH=docs\n", encoding="utf-8")
    assert cli.use(project) == 0
    assert store.read_text(encoding="utf-8") == str(project)
    assert cli.read_remembered_project() == project


def test_read_remembered_project_ignores_deleted_directory(tmp_path, monkeypatch):
    store = tmp_path / "project"
    store.write_text(str(tmp_path / "gone"), encoding="utf-8")
    monkeypatch.setattr(cli, "remember_file", lambda: store)
    assert cli.read_remembered_project() is None


def test_main_reports_missing_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "read_remembered_project", lambda: None)
    assert cli.main(["sync"]) == 2
    assert "找不到 SunDocs 项目目录" in capsys.readouterr().out


def test_main_prints_version_without_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "read_remembered_project", lambda: None)
    assert cli.main(["--version"]) == 0
    assert "sundocs " in capsys.readouterr().out


def test_main_use_records_directory(tmp_path, monkeypatch, capsys):
    store = tmp_path / "store" / "project"
    monkeypatch.setattr(cli, "remember_file", lambda: store)
    project = tmp_path / "proj"
    project.mkdir()
    (project / "sundocs.env").write_text("SUNDOCS_REPO_PATH=docs\n", encoding="utf-8")
    assert cli.main(["use", str(project)]) == 0
    assert "已记住项目目录" in capsys.readouterr().out
    assert cli.read_remembered_project() == project


def test_status_prints_summary(tmp_path, docs_repo, capsys, monkeypatch):
    payload = {
        "document_dir": str(docs_repo.path),
        "index": {"documents": 3, "chunks": 41},
        "index_mode": "hybrid",
        "last_run": {"ok": True, "error": None},
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.status(settings) == 0
    out = capsys.readouterr().out
    assert "3 篇文档 / 41 个片段" in out
    assert "最近一次同步：成功" in out


def test_status_reports_not_running(tmp_path, docs_repo, capsys, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("refused")

    monkeypatch.setattr(cli.urllib.request, "urlopen", boom)
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.status(settings) == 1
    assert "没有在运行" in capsys.readouterr().out


class FakeSyncResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self._payload).encode("utf-8")


def test_describe_sync_lists_changed_files():
    lines = cli.describe_sync(
        {
            "ok": True,
            "revision": "abc123def456",
            "index": {"indexed": ["docs/a.md", "docs/b.md"], "removed": ["docs/old.md"], "failed": {}},
        }
    )
    text = "\n".join(lines)
    assert "更新了 2 篇" in text and "+ docs/a.md" in text
    assert "删除了 1 篇" in text and "- docs/old.md" in text
    assert "版本：abc123def4" in text


def test_describe_sync_reports_no_change():
    lines = cli.describe_sync({"ok": True, "index": {"indexed": [], "removed": [], "failed": {}}})
    assert any("没有变化" in line for line in lines)


def test_describe_sync_lists_failures_and_feishu():
    lines = cli.describe_sync(
        {
            "ok": False,
            "index": {"indexed": [], "removed": [], "failed": {"docs/x.md": "模型接口失败"}},
            "feishu": {"created": ["a"], "updated": ["b", "c"], "archived": [], "failed": {"d": "x"}},
        }
    )
    text = "\n".join(lines)
    assert "docs/x.md" in text and "模型接口失败" in text
    assert "飞书：新建 1、更新 2、归档 0" in text
    assert "飞书：1 篇失败" in text


def test_sync_prints_result(tmp_path, docs_repo, capsys, monkeypatch):
    payload = {"ok": True, "revision": "r1", "index": {"indexed": ["docs/a.md"], "removed": [], "failed": {}}}
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda *a, **k: FakeSyncResponse(payload))
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.sync(settings) == 0
    out = capsys.readouterr().out
    assert "更新了 1 篇" in out and "docs/a.md" in out


def test_sync_starts_service_when_down_then_retries(tmp_path, docs_repo, capsys, monkeypatch):
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionRefusedError(10061, "由于目标计算机积极拒绝，无法连接。")
        return FakeSyncResponse({"ok": True, "revision": "r1", "index": {"indexed": [], "removed": [], "failed": {}}})

    monkeypatch.setattr(cli.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(cli, "_start_background_and_wait", lambda settings, seconds=60.0: True)
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.sync(settings) == 0
    out = capsys.readouterr().out
    assert "服务当前没有响应" in out and "已启动" in out
    assert "没有变化" in out


def test_sync_fails_cleanly_when_start_fails(tmp_path, docs_repo, capsys, monkeypatch):
    def boom(*args, **kwargs):
        raise ConnectionRefusedError(10061, "refused")

    monkeypatch.setattr(cli.urllib.request, "urlopen", boom)
    monkeypatch.setattr(cli, "_start_background_and_wait", lambda settings, seconds=60.0: False)
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.sync(settings) == 1
    assert "启动失败" in capsys.readouterr().out


def test_sync_reports_pending(tmp_path, docs_repo, capsys, monkeypatch):
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda *a, **k: FakeSyncResponse({"pending": True}))
    settings = make_settings(tmp_path, docs_repo.path)
    assert cli.sync(settings) == 0
    assert "仍在进行" in capsys.readouterr().out

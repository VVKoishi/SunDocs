import json

from fakes import FakeEmbedder, FakeFeishu
from helpers import make_settings

from sundocs.engine import Engine
from sundocs.feishu.client import FeishuError
from sundocs.gitrepo import GitRepo
from sundocs.index import Index
from sundocs.state import StateStore

HOME = "# Home\n\nwelcome text"


def build(tmp_path, docs_repo, embedder=None, feishu=None, **env):
    settings = make_settings(tmp_path, docs_repo.path, **env)
    store = StateStore(settings.state_file)
    index = Index(settings.index_file, embedder, "emb" if embedder else "")
    return settings, store, index, Engine(settings, GitRepo(docs_repo.path), store, index, feishu)


def test_publishes_and_indexes(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    rev = docs_repo.commit()
    settings, store, index, engine = build(tmp_path, docs_repo)
    result = engine.run()
    assert result.ok and result.revision == rev and result.index.indexed == ["index.mdx"]
    assert (settings.publish_dir / "index.mdx").read_text(encoding="utf-8").endswith(HOME)
    state = store.load()
    assert state.published_revision == rev and state.synced_revision == rev
    assert index.search("welcome").hits[0].path == "index.mdx"


def test_run_installs_loader_after_checkout(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    settings, _, _, engine = build(tmp_path, docs_repo)
    engine.run()
    assert (settings.publish_dir / "sun-loader.js").exists()
    docs_repo.write("a.md", "# A")
    docs_repo.commit()
    engine.run()
    assert (settings.publish_dir / "a.md").exists()
    assert (settings.publish_dir / "sun-loader.js").exists()


def test_uncommitted_and_other_branch_are_ignored(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    settings, _, index, engine = build(tmp_path, docs_repo)
    engine.run()

    docs_repo.write("index.mdx", "# Home\n\ndraft text")
    engine.run()
    docs_repo.git("checkout", "-q", "-b", "feature")
    docs_repo.write("other.mdx", "# Other\n\nother text")
    docs_repo.commit()
    engine.run()

    assert (settings.publish_dir / "index.mdx").read_text(encoding="utf-8").endswith(HOME)
    assert not (settings.publish_dir / "other.mdx").exists()
    assert index.search("draft").hits == []
    assert index.search("other").hits == []


def test_failed_embedding_does_not_advance_synced_revision(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    first = docs_repo.commit()
    emb = FakeEmbedder()
    _, store, _, engine = build(tmp_path, docs_repo, emb)
    engine.run()
    docs_repo.write("index.mdx", "# Home\n\nv2 text")
    second = docs_repo.commit()
    emb.fail_on = "v2"
    result = engine.run()
    assert not result.ok and "index.mdx" in result.index.failed
    state = store.load()
    assert state.published_revision == second and state.synced_revision == first


def test_reset_branch_is_handled_by_hash_comparison(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    first = docs_repo.commit()
    docs_repo.write("extra.md", "# Extra\n\nextra text")
    docs_repo.commit()
    settings, store, index, engine = build(tmp_path, docs_repo)
    engine.run()
    assert index.stats()["documents"] == 2

    docs_repo.git("reset", "-q", "--hard", first)
    result = engine.run()
    assert result.ok and result.index.removed == ["extra.md"]
    assert index.stats()["documents"] == 1
    assert not (settings.publish_dir / "extra.md").exists()
    assert store.load().synced_revision == first


def test_missing_branch_is_error(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    _, _, _, engine = build(tmp_path, docs_repo, SUNDOCS_BRANCH="release")
    result = engine.run()
    assert not result.ok and "release" in result.error


def test_feishu_enabled_later_creates_all_pages(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    build(tmp_path, docs_repo)[3].run()
    fake = FakeFeishu()
    _, _, _, engine = build(tmp_path, docs_repo, feishu=fake, FEISHU_ENABLED="true", FEISHU_ROOT_NODE_TOKEN="root")
    result = engine.run()
    assert result.ok and result.feishu_check.ok
    assert fake.children("root") == ["index"]


def test_feishu_check_failure_keeps_index_and_fails_run(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    rev = docs_repo.commit()
    fake = FakeFeishu()
    fake.auth_error = FeishuError("credentials", 10014, "bad secret")
    _, store, _, engine = build(tmp_path, docs_repo, feishu=fake, FEISHU_ENABLED="true", FEISHU_ROOT_NODE_TOKEN="root")
    result = engine.run()
    assert not result.ok
    assert result.feishu_check.stage == "credentials" and result.feishu is None
    assert store.load().synced_revision == rev
    assert result.summary()["feishu_check"]["stage"] == "credentials"


def test_run_generates_navigation_from_tabs(tmp_path, docs_repo):
    docs_repo.write("docs.json", '{"navigation": {"groups": []}, "sundocs": {"tabs": ["guides"]}}')
    docs_repo.write("guides/入门/a.mdx", "# A")
    docs_repo.commit()
    settings, _, _, engine = build(tmp_path, docs_repo)
    engine.run()
    data = json.loads((settings.publish_dir / "docs.json").read_text(encoding="utf-8"))
    assert data["navigation"]["tabs"][0]["pages"] == [{"group": "入门", "pages": ["guides/入门/a"]}]
    assert "sundocs" not in data


def test_structure_change_notifies_but_content_edit_does_not(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    _, _, _, engine = build(tmp_path, docs_repo)
    calls = []
    engine.on_structure_change = lambda: calls.append(1)

    engine.run()
    assert calls == []  # 首次发布：mint 还没起来，无需重启

    docs_repo.write("index.mdx", "# Home\n\nedited")
    docs_repo.commit()
    engine.run()
    assert calls == []  # 只改正文：mint 热更新即可

    docs_repo.write("guides/new.mdx", "# New")
    docs_repo.commit()
    engine.run()
    assert calls == [1]  # 新增页面：mint 在 Windows 上热更新会写入反斜杠路径，需要重启

    docs_repo.git("mv", "guides/new.mdx", "guides/renamed.mdx")
    docs_repo.commit()
    engine.run()
    assert calls == [1, 1]

    docs_repo.git("rm", "-q", "guides/renamed.mdx")
    docs_repo.commit()
    engine.run()
    assert calls == [1, 1, 1]


def test_publish_prepares_site_for_the_repo_folder(tmp_path, docs_repo):
    import json

    docs_repo.write("docs.json", json.dumps({"name": "别人的站点", "navigation": {"groups": []}, "sundocs": {"tabs": [{"path": ".", "name": "别名"}]}}, ensure_ascii=False))
    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n欢迎")
    docs_repo.write("specs/2026-10-13-some-design.md", "# 设计\n\n正文")
    docs_repo.write("plans/p.md", "# 计划")
    docs_repo.commit()
    settings, _, _, engine = build(tmp_path, docs_repo)
    assert engine.run().ok
    publish = settings.publish_dir
    data = json.loads((publish / "docs.json").read_text(encoding="utf-8"))
    assert data["name"] == "SunDocs" and data["favicon"] == "/sun-favicon.svg" and "sundocs" not in data
    tab = data["navigation"]["tabs"][0]
    assert tab["tab"] == "别名" and tab["pages"][0] == "index" and [g["group"] for g in tab["pages"][1:]] == ["plans", "specs"]
    assert (publish / "specs/2026-10-13-some-design.md").read_text(encoding="utf-8").startswith(
        '---\ntitle: "2026-10-13-some-design"\n---'
    )
    assert (publish / "index.mdx").read_text(encoding="utf-8").startswith("---\ntitle: 首页")
    assert (publish / "sun-style.css").exists() and (publish / "sun-favicon.svg").exists()


def test_publish_defaults_root_tab_to_the_repo_folder_name(tmp_path, docs_repo):
    import json

    docs_repo.write("docs.json", json.dumps({"navigation": {"groups": []}, "sundocs": {"tabs": ["."]}}))
    docs_repo.write("a/x.md", "# x")
    docs_repo.write("b/y.md", "# y")
    docs_repo.commit()
    settings, _, _, engine = build(tmp_path, docs_repo)
    engine.run()
    data = json.loads((settings.publish_dir / "docs.json").read_text(encoding="utf-8"))
    assert data["navigation"]["tabs"][0]["tab"] == docs_repo.path.name

import json

from fakes import FakeEmbedder, FakeFeishu
from helpers import make_settings

from sundocs.engine import Engine
from sundocs.feishu.client import FeishuError
from sundocs.filesource import FileSource
from sundocs.index import Index
from sundocs.state import StateStore

HOME = "# Home\n\nwelcome text"


def build(tmp_path, docs_repo, embedder=None, feishu=None, **env):
    settings = make_settings(tmp_path, docs_repo.path, **env)
    store = StateStore(settings.state_file)
    index = Index(settings.index_file, embedder, "emb" if embedder else "")
    return settings, store, index, Engine(settings, FileSource(docs_repo.path), store, index, feishu)


def content_rev(path) -> str:
    return FileSource(path).scan().revision


def test_publishes_and_indexes(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    settings, store, index, engine = build(tmp_path, docs_repo)
    result = engine.run()
    assert result.ok and result.revision == content_rev(docs_repo.path) and result.index.indexed == ["docs/index.mdx"]
    published = (settings.publish_dir / "docs" / "index.mdx").read_text(encoding="utf-8")
    assert published.endswith(HOME)
    state = store.load()
    assert state.published_revision == result.revision and state.synced_revision == result.revision
    assert index.search("welcome").hits[0].path == "docs/index.mdx"


def test_run_installs_loader_after_checkout(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    settings, _, _, engine = build(tmp_path, docs_repo)
    engine.run()
    assert (settings.publish_dir / "sun-loader.js").exists()
    docs_repo.write("a.md", "# A")
    docs_repo.commit()
    engine.run()
    assert (settings.publish_dir / "docs" / "a.md").exists()
    assert (settings.publish_dir / "sun-loader.js").exists()


def test_directory_edits_publish_without_a_commit(tmp_path, docs_repo):
    docs = tmp_path / "plain"
    docs.mkdir()
    (docs / "index.mdx").write_text(HOME, encoding="utf-8")
    settings = make_settings(tmp_path, docs)
    engine = Engine(settings, FileSource(docs), StateStore(settings.state_file), Index(settings.index_file), None)
    assert engine.run().ok
    plain = (settings.publish_dir / "plain" / "index.mdx").read_text(encoding="utf-8")
    assert plain.endswith(HOME)
    assert not (docs / ".git").exists()

    (docs / "index.mdx").write_text("# Home\n\ndraft text", encoding="utf-8")
    (docs / "other.mdx").write_text("# Other\n\nother text", encoding="utf-8")
    result = engine.run()
    assert result.ok and result.index.indexed == ["plain/index.mdx", "plain/other.mdx"]
    assert (settings.publish_dir / "plain" / "other.mdx").exists()
    assert engine._index.search("draft").hits[0].path == "plain/index.mdx"


def test_failed_embedding_does_not_advance_synced_revision(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    first = content_rev(docs_repo.path)
    emb = FakeEmbedder()
    _, store, _, engine = build(tmp_path, docs_repo, emb)
    engine.run()
    docs_repo.write("index.mdx", "# Home\n\nv2 text")
    second = content_rev(docs_repo.path)
    emb.fail_on = "v2"
    result = engine.run()
    assert not result.ok and "docs/index.mdx" in result.index.failed
    state = store.load()
    assert state.published_revision == second and state.synced_revision == first


def test_reset_branch_is_handled_by_hash_comparison(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    docs_repo.write("extra.md", "# Extra\n\nextra text")
    settings, store, index, engine = build(tmp_path, docs_repo)
    engine.run()
    assert index.stats()["documents"] == 2

    docs_repo.delete("extra.md")
    result = engine.run()
    assert result.ok and result.index.removed == ["docs/extra.md"]
    assert index.stats()["documents"] == 1
    assert not (settings.publish_dir / "extra.md").exists()
    assert store.load().synced_revision == content_rev(docs_repo.path)


def test_missing_directory_is_error(tmp_path):
    missing = tmp_path / "missing-docs"
    settings = make_settings(tmp_path, missing)
    engine = Engine(settings, FileSource(missing), StateStore(settings.state_file), Index(settings.index_file), None)
    result = engine.run()
    assert not result.ok and "不存在" in result.error


def test_feishu_enabled_later_creates_all_pages(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    docs_repo.commit()
    build(tmp_path, docs_repo)[3].run()
    fake = FakeFeishu()
    _, _, _, engine = build(tmp_path, docs_repo, feishu=fake, FEISHU_ENABLED="true", FEISHU_ROOT_NODE_TOKEN="root")
    result = engine.run()
    assert result.ok and result.feishu_check.ok
    assert fake.children("root") == ["docs"]
    assert fake.children(fake.token_of("docs")) == ["index"]


def test_feishu_check_failure_keeps_index_and_fails_run(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    fake = FakeFeishu()
    fake.auth_error = FeishuError("credentials", 10014, "bad secret")
    _, store, _, engine = build(tmp_path, docs_repo, feishu=fake, FEISHU_ENABLED="true", FEISHU_ROOT_NODE_TOKEN="root")
    result = engine.run()
    assert not result.ok
    assert result.feishu_check.stage == "credentials" and result.feishu is None
    assert store.load().synced_revision == content_rev(docs_repo.path)
    assert result.summary()["feishu_check"]["stage"] == "credentials"


def test_run_generates_navigation_from_tabs(tmp_path, docs_repo):
    docs_repo.write("docs.json", '{"navigation": {"groups": []}, "sundocs": {"tabs": ["guides"]}}')
    docs_repo.write("guides/入门/a.mdx", "# A")
    docs_repo.commit()
    settings, _, _, engine = build(tmp_path, docs_repo)
    engine.run()
    data = json.loads((settings.publish_dir / "docs.json").read_text(encoding="utf-8"))
    assert data["navigation"]["tabs"][0]["pages"] == [{"group": "入门", "pages": ["docs/guides/入门/a"]}]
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


def test_excluded_directory_is_not_built_shown_or_readable(tmp_path, docs_repo):
    import json

    from sundocs.knowledge import KnowledgeBase

    docs_repo.write(
        "docs.json",
        json.dumps({"sundocs": {"tabs": ["."], "exclude": ["superpowers"]}}, ensure_ascii=False),
    )
    docs_repo.write("keep.md", "# Keep\n\nkeep text")
    docs_repo.write("superpowers/plans/secret.md", "# Secret\n\nsecret text")
    settings, _, index, engine = build(tmp_path, docs_repo)
    assert engine.run().ok
    assert (settings.publish_dir / "docs" / "keep.md").exists()
    assert not (settings.publish_dir / "keep.md").exists()
    assert not (settings.publish_dir / "superpowers").exists()
    assert not (settings.publish_dir / "docs" / "superpowers").exists()
    assert not (settings.snapshot_dir / "superpowers").exists()
    assert index.search("keep").hits
    assert index.search("secret").hits == []
    paths = KnowledgeBase(settings.snapshot_dir).paths
    assert "docs/keep.md" in paths
    assert "keep.md" not in paths
    assert "superpowers/plans/secret.md" not in paths
    assert "docs/superpowers/plans/secret.md" not in paths
    nav = json.loads((settings.publish_dir / "docs.json").read_text(encoding="utf-8"))
    assert "superpowers" not in json.dumps(nav, ensure_ascii=False)


def test_publish_prepares_site_for_the_repo_folder(tmp_path, docs_repo):
    import json

    docs_repo.write("docs.json", json.dumps({"name": "别人的站点", "navigation": {"groups": []}, "sundocs": {"tabs": [{"path": ".", "name": "Team Docs"}]}}, ensure_ascii=False))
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
    assert tab["tab"] == "Team Docs" and tab["pages"][0] == f"{docs_repo.path.name}/index" and [g["group"] for g in tab["pages"][1:]] == ["plans", "specs"]
    assert (publish / docs_repo.path.name / "specs/2026-10-13-some-design.md").read_text(encoding="utf-8").startswith(
        '---\ntitle: "2026-10-13-some-design"\n---'
    )
    assert (publish / docs_repo.path.name / "index.mdx").read_text(encoding="utf-8").startswith("---\ntitle: 首页")
    assert not (publish / "index.mdx").exists()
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
    tab = data["navigation"]["tabs"][0]
    assert tab["tab"] == docs_repo.path.name
    assert tab["pages"] == [
        {"group": "a", "pages": [f"{docs_repo.path.name}/a/x"]},
        {"group": "b", "pages": [f"{docs_repo.path.name}/b/y"]},
    ]


def test_alias_becomes_url_prefix_and_feishu_parent(tmp_path, docs_repo):
    from sundocs.chat import site_url
    from sundocs.filesource import published_docset
    from sundocs.knowledge import KnowledgeBase

    docs_repo.write(
        "docs.json",
        json.dumps(
            {"sundocs": {"tabs": [{"path": ".", "name": "Team Docs"}], "exclude": ["secret-dir"]}},
            ensure_ascii=False,
        ),
    )
    docs_repo.write("guides/start.md", "See [other](/guides/other) and [rel](other.md).\n")
    docs_repo.write("guides/other.md", "# Other\n\nunique-marker-text")
    docs_repo.write("secret-dir/hidden.md", "# Hidden\n\nhidden text")
    fake = FakeFeishu()
    settings, _, index, engine = build(
        tmp_path, docs_repo, feishu=fake, FEISHU_ENABLED="true", FEISHU_ROOT_NODE_TOKEN="root"
    )
    assert engine.run().ok
    slug = docs_repo.path.name
    publish = settings.publish_dir
    assert (publish / slug / "guides" / "start.md").is_file()
    assert not (publish / "guides").exists()
    text = (publish / slug / "guides" / "start.md").read_text(encoding="utf-8")
    assert f"](/{slug}/guides/other)" in text
    assert "](other.md)" in text
    assert "](/guides/other)" not in text
    nav = json.loads((publish / "docs.json").read_text(encoding="utf-8"))
    dumped = json.dumps(nav["navigation"], ensure_ascii=False)
    assert nav["navigation"]["tabs"][0]["tab"] == "Team Docs"
    assert f"{slug}/guides/start" in dumped and f"{slug}/guides/other" in dumped
    assert "secret-dir" not in dumped
    assert not (publish / slug / "secret-dir").exists()
    kb = KnowledgeBase(settings.snapshot_dir)
    assert f"{slug}/guides/start.md" in kb.paths
    assert "guides/start.md" not in kb.paths
    assert "error" in kb.read_file("guides/start.md")
    assert "See" in kb.read_file(f"{slug}/guides/start.md")["content"]
    assert f"{slug}/secret-dir/hidden.md" not in kb.paths
    docs = published_docset(settings.snapshot_dir, slug)
    assert docs.resolve_site_path(f"/{slug}/guides/start") == f"{slug}/guides/start.md"
    assert docs.resolve_site_path("/guides/start") is None
    assert docs.resolve_site_path(f"/{slug}/secret-dir/hidden") is None
    hit = index.search("unique-marker-text").hits[0]
    assert hit.path == f"{slug}/guides/other.md"
    assert site_url(hit.path) == f"/{slug}/guides/other"
    assert index.search("hidden").hits == []
    assert fake.children("root") == [slug]
    assert fake.nodes[fake.token_of("guides")]["parent"] == fake.token_of(slug)


def test_missing_prefix_marker_republishes_without_a_content_change(tmp_path, docs_repo):
    docs_repo.write("index.mdx", HOME)
    settings, _, _, engine = build(tmp_path, docs_repo)
    assert engine.run().ok
    marker = settings.data_dir / "library-prefix"
    assert marker.read_text(encoding="utf-8") == "docs"
    marker.unlink()
    (settings.publish_dir / "docs" / "index.mdx").unlink()
    assert engine.run().ok
    assert (settings.publish_dir / "docs" / "index.mdx").is_file()
    assert marker.read_text(encoding="utf-8") == "docs"

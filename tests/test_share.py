from urllib.parse import quote

import pytest

from sundocs.share import ALPHABET, LinkStore, normalize_target


def make_store(tmp_path):
    return LinkStore(tmp_path / "links.sqlite")


def test_normalize_keeps_site_paths():
    assert normalize_target("/docs/背包道具/宠物扩容基础背包") == "/docs/背包道具/宠物扩容基础背包"
    assert normalize_target("docs/a") == "/docs/a"
    assert normalize_target("/docs/a#4-转移规则") == "/docs/a#4-转移规则"
    assert normalize_target("/docs/a?x=1") == "/docs/a?x=1"


def test_normalize_takes_path_from_absolute_url():
    assert normalize_target("http://10.104.0.35/docs/背包?q=1") == "/docs/背包?q=1"


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_normalize_rejects_empty(raw):
    assert normalize_target(raw or "") is None


@pytest.mark.parametrize(
    "raw",
    ["/docs/../../etc/passwd", "//evil.example/x", "/docs/a\nb", "/docs/a\rb"],
)
def test_normalize_rejects_unsafe_values(raw):
    assert normalize_target(raw) is None


def test_code_alphabet_skips_lookalikes():
    for char in "0O1lI":
        assert char not in ALPHABET


def test_create_and_resolve_round_trip(tmp_path):
    store = make_store(tmp_path)
    link = store.create("/docs/背包道具")
    assert len(link.code) == 7 and link.path == "/docs/背包道具"
    assert store.resolve(link.code) == "/docs/背包道具"


def test_same_path_reuses_the_code(tmp_path):
    store = make_store(tmp_path)
    first = store.create("/docs/a")
    second = store.create("/docs/a")
    assert first.code == second.code
    assert store.count() == 1


def test_different_paths_get_different_codes(tmp_path):
    store = make_store(tmp_path)
    a = store.create("/docs/a")
    b = store.create("/docs/b")
    assert a.code != b.code
    assert store.count() == 2


def test_resolve_counts_hits(tmp_path):
    store = make_store(tmp_path)
    link = store.create("/docs/a")
    store.resolve(link.code)
    store.resolve(link.code)
    again = store.create("/docs/a")
    assert again.hits == 2


@pytest.mark.parametrize("code", ["", "nope", "x" * 100])
def test_resolve_unknown_code_returns_none(tmp_path, code):
    assert make_store(tmp_path).resolve(code) is None


def test_codes_survive_reopening(tmp_path):
    path = tmp_path / "links.sqlite"
    link = LinkStore(path).create("/docs/a")
    assert LinkStore(path).resolve(link.code) == "/docs/a"


def test_shared_link_redirects_to_chinese_url(tmp_path, docs_repo):
    from fakes import FakeChat  # noqa: F401  (保持与其它 web 测试一致的导入习惯)
    from helpers import make_settings
    from starlette.testclient import TestClient

    from sundocs.docset import DocSet
    from sundocs.filesource import FileSource
    from sundocs.index import Index
    from sundocs.mcp_server import build_mcp
    from sundocs.scheduler import Scheduler
    from sundocs.state import State, StateStore
    from sundocs.web import create_app

    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n# Home\n\n欢迎")
    settings = make_settings(tmp_path, docs_repo.path)
    snap = FileSource(docs_repo.path).scan()
    snap.sync_into(settings.snapshot_dir)
    store = StateStore(settings.state_file)
    store.save(State(published_revision=snap.revision))
    index = Index(settings.index_file)
    index.sync(DocSet.from_blobs(snap.files, snap.read), snap.read)
    links = LinkStore(tmp_path / "links.sqlite")
    app = create_app(
        settings, store, index, Scheduler(engine=None, poll_interval=1),
        build_mcp(settings.snapshot_dir, store, index), None, None, links,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    target = "/docs/背包道具/宠物扩容基础背包#4-转移规则"
    created = client.post("/sun/share", json={"path": target})
    assert created.status_code == 200
    body = created.json()
    assert body["path"] == target and body["url"].endswith(f"/s/{body['code']}")

    opened = client.get(f"/s/{body['code']}", follow_redirects=False)
    assert opened.status_code == 302
    assert opened.headers["location"] == quote(target, safe="/#?=")


def test_share_rejects_bad_path(tmp_path, docs_repo):
    from helpers import make_settings
    from starlette.testclient import TestClient

    from sundocs.docset import DocSet
    from sundocs.filesource import FileSource
    from sundocs.index import Index
    from sundocs.mcp_server import build_mcp
    from sundocs.scheduler import Scheduler
    from sundocs.state import State, StateStore
    from sundocs.web import create_app

    docs_repo.write("index.mdx", "# Home")
    settings = make_settings(tmp_path, docs_repo.path)
    snap = FileSource(docs_repo.path).scan()
    snap.sync_into(settings.snapshot_dir)
    store = StateStore(settings.state_file)
    store.save(State(published_revision=snap.revision))
    index = Index(settings.index_file)
    index.sync(DocSet.from_blobs(snap.files, snap.read), snap.read)
    links = LinkStore(tmp_path / "links.sqlite")
    app = create_app(
        settings, store, index, Scheduler(engine=None, poll_interval=1),
        build_mcp(settings.snapshot_dir, store, index), None, None, links,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.post("/sun/share", json={"path": "//evil.example"}).status_code == 400
    assert client.get("/s/doesnotexist").status_code == 404

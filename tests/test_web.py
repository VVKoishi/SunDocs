import json

from fakes import FakeChat
from helpers import make_settings
from starlette.testclient import TestClient

from sundocs.chat import site_url
from sundocs.docset import DocSet
from sundocs.filesource import FileSource
from sundocs.index import Index
from sundocs.llm import LLMError
from sundocs.mcp_server import build_mcp
from sundocs.scheduler import Scheduler
from sundocs.state import State, StateStore
from sundocs.web import create_app

LLM = {"LLM_API_BASE": "http://llm", "LLM_API_KEY": "k", "LLM_MODEL": "chat"}


class StubSupervisor:
    def status(self):
        return {"mint": {"running": True}}


def make_client(tmp_path, docs_repo, chat=None, client=("testclient", 50000), **env):
    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n# Home\n\n欢迎")
    docs_repo.write("guides/start.md", "# Start\n\n安装步骤")
    settings = make_settings(tmp_path, docs_repo.path, **env)
    snap = FileSource(docs_repo.path).scan()
    snap.sync_into(settings.snapshot_dir)
    store = StateStore(settings.state_file)
    store.save(State(published_revision=snap.revision))
    index = Index(settings.index_file)
    index.sync(DocSet.from_blobs(snap.files, snap.read), snap.read)
    scheduler = Scheduler(engine=None, poll_interval=1)
    app = create_app(
        settings, store, index, scheduler, build_mcp(settings.snapshot_dir, store, index), chat, StubSupervisor()
    )
    return TestClient(app, client=client), scheduler, snap.revision


def events(text):
    out = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        out.append((fields["event"], json.loads(fields["data"])))
    return out


def test_source_and_raw(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    with client:
        resp = client.get("/sun/source", params={"path": "/guides/start"})
        assert resp.status_code == 200 and resp.text == "# Start\n\n安装步骤"
        assert resp.headers["content-type"].startswith("text/markdown")
        assert client.get("/sun/raw/guides/start.md").text == "# Start\n\n安装步骤"
        assert client.get("/sun/raw/index.md").text.startswith("---\ntitle: 首页")
        assert client.get("/sun/source", params={"path": "/../x"}).status_code == 404
        assert client.get("/sun/raw/guides/missing.md").status_code == 404


def test_static_serves_loader_with_no_cache(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    r = client.get("/sun/static/sun-loader.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache"


def test_static_rejects_traversal(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    assert client.get("/sun/static/../web.py").status_code == 404
    assert client.get("/sun/static/%2e%2e/web.py").status_code == 404


def test_health(tmp_path, docs_repo):
    client, _, rev = make_client(tmp_path, docs_repo)
    with client:
        body = client.get("/sun/health").json()
    assert body["published_revision"] == rev
    assert body["document_dir"] == str(docs_repo.path)
    assert body["sync_schedule"] == "local-midnight"
    assert body["sync_interval_seconds"] is None
    assert 0 < body["next_sync_in_seconds"] <= 86400
    assert body["processes"] == {"mint": {"running": True}}
    assert body["index"]["documents"] == 2 and body["index_mode"] == "keyword"
    assert body["chat_configured"] is False
    assert body["feishu"]["enabled"] is False


def test_sync_only_from_local(tmp_path, docs_repo):
    client, scheduler, _ = make_client(tmp_path, docs_repo, client=("127.0.0.1", 50000))
    with client:
        assert client.post("/sun/sync", headers={"X-Forwarded-For": "192.168.1.20"}).status_code == 403
        assert scheduler._forced is False
    assert scheduler._forced is False


def test_sync_returns_result_after_the_run(tmp_path, docs_repo, monkeypatch):
    import threading
    import time

    import sundocs.web as web
    from sundocs.engine import RunResult

    client, scheduler, _ = make_client(tmp_path, docs_repo, client=("127.0.0.1", 50000))
    monkeypatch.setattr(web, "SYNC_WAIT_SECONDS", 10.0)

    class SyncEngine:
        def head(self):
            return "rev-1"

        def run(self):
            return RunResult(revision="rev-1")

    scheduler._engine = SyncEngine()

    def runner():
        # 后台线程角色：等触发后跑一轮，模拟 run_forever 的行为。
        while not scheduler._forced:
            time.sleep(0.01)
        scheduler.tick()

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    with client:
        resp = client.post("/sun/sync")
    thread.join(timeout=5)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["revision"] == "rev-1"
    assert scheduler.last_result is not None


def test_mcp_accepts_lan_host_header(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    with client:
        resp = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
            },
            headers={"Accept": "application/json, text/event-stream", "Host": "192.168.1.10:8000"},
        )
    assert resp.status_code == 200
    assert resp.json()["result"]["serverInfo"]["name"] == "sundocs"


def test_chat_page(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    with client:
        resp = client.get("/sun/chat", params={"page": "/guides/start"})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/html")
    assert "/sun/chat/api" in resp.text and "sundocs-chat" in resp.text


def test_chat_unconfigured_returns_503(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    with client:
        resp = client.post("/sun/chat/api", json={"question": "怎么安装"})
    assert resp.status_code == 503
    assert "LLM_API_KEY" in resp.json()["error"]


def test_chat_streams_sources_then_deltas(tmp_path, docs_repo):
    chat = FakeChat(["好的", "[1]"])
    client, _, _ = make_client(tmp_path, docs_repo, chat=chat, **LLM)
    with client:
        assert client.post("/sun/chat/api", json={"question": " "}).status_code == 400
        resp = client.post("/sun/chat/api", json={"question": "怎么安装", "page": "/guides/start", "history": []})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    got = events(resp.text)
    assert [name for name, _ in got] == ["sources", "delta", "delta", "usage", "done"]
    usage = [data for name, data in got if name == "usage"][0]
    assert usage["model"] == "chat" and isinstance(usage["seconds"], float)
    first = got[0][1]["sources"][0]
    assert first == {"n": 1, "title": "start", "heading": "Start", "path": "guides/start.md", "url": site_url("guides/start.md")}
    assert [data["text"] for name, data in got if name == "delta"] == ["好的", "[1]"]
    call = chat.event_calls[0]
    assert call["model"] == "chat" and call["messages"][0]["role"] == "system"
    assert [t["function"]["name"] for t in call["tools"]] == ["list_files", "read_file"]  # 只读的列出、读取两个工具


def test_chat_quote_reaches_prompt_but_not_retrieval(tmp_path, docs_repo, monkeypatch):
    queries = []
    original = Index.search

    def recording(self, query, limit=8, **kwargs):
        queries.append(query)
        return original(self, query, limit, **kwargs)

    monkeypatch.setattr(Index, "search", recording)
    chat = FakeChat(["好"])
    client, _, _ = make_client(tmp_path, docs_repo, chat=chat, **LLM)
    with client:
        resp = client.post("/sun/chat/api", json={"question": "安装", "quote": "欢迎"})
        client.post("/sun/chat/api", json={"question": "安装", "quote": 123})
    assert resp.status_code == 200
    assert queries == ["安装", "安装"]
    assert "用户引用了页面中的这段内容：\n欢迎" in chat.event_calls[0]["messages"][-1]["content"]
    assert "用户引用了" not in chat.event_calls[1]["messages"][-1]["content"]


def test_search_returns_site_urls(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    body = client.get("/sun/search", params={"q": "安装"}).json()
    assert body["hits"][0]["url"] == site_url("guides/start.md")
    assert body["hits"][0]["title"] == "start"
    assert set(body["hits"][0]) == {"path", "url", "title", "heading", "snippet", "score"}
    assert client.get("/sun/search", params={"q": "安装", "limit": "abc"}).status_code == 200


def test_search_empty_query(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    assert client.get("/sun/search", params={"q": "  "}).json()["hits"] == []
    assert client.get("/sun/search").json()["hits"] == []


def test_search_index_failure_returns_503(tmp_path, docs_repo, monkeypatch):
    def broken(self, query, limit=8):
        raise RuntimeError("数据库被锁")

    monkeypatch.setattr(Index, "search", broken)
    client, _, _ = make_client(tmp_path, docs_repo)
    resp = client.get("/sun/search", params={"q": "安装"})
    assert resp.status_code == 503
    assert resp.json()["error"].startswith("搜索暂不可用：")


def test_chat_error_event(tmp_path, docs_repo):
    chat = FakeChat(pieces=(), error=LLMError("对话接口返回 401：invalid key"))
    client, _, _ = make_client(tmp_path, docs_repo, chat=chat, **LLM)
    with client:
        resp = client.post("/sun/chat/api", json={"question": "怎么安装"})
    got = events(resp.text)
    assert [name for name, _ in got] == ["sources", "error"]
    assert "401" in got[1][1]["message"]


def test_chat_unexpected_exception_emits_error_event(tmp_path, docs_repo):
    chat = FakeChat(pieces=("半句",), error=AttributeError("'NoneType' object has no attribute 'x'"))
    client, _, _ = make_client(tmp_path, docs_repo, chat=chat, **LLM)
    with client:
        resp = client.post("/sun/chat/api", json={"question": "怎么安装"})
    got = events(resp.text)
    assert [name for name, _ in got] == ["sources", "delta", "error"]
    assert got[2][1]["message"].startswith("问答出错：AttributeError: ")


def test_nav_endpoint_serves_tab_menu_from_published_docs_json(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    settings = make_settings(tmp_path, docs_repo.path)
    settings.publish_dir.mkdir(parents=True, exist_ok=True)
    navigation = {
        "tabs": [
            {"tab": "docs", "pages": ["index", {"group": "a", "pages": ["a/x"]}, {"group": "b", "pages": ["b/y", "b/z"]}]}
        ]
    }
    (settings.publish_dir / "docs.json").write_text(json.dumps({"navigation": navigation}), encoding="utf-8")
    with client:
        resp = client.get("/sun/nav")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"
    assert [i["name"] for i in resp.json()["tabs"][0]["items"]] == ["a", "b"]
    assert resp.json()["tabs"][0]["items"][1]["href"] == "/b/y"


def test_nav_endpoint_without_published_docs_json_is_empty(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    with client:
        assert client.get("/sun/nav").json() == {"tabs": []}


def test_suggest_returns_questions_for_the_page_and_caches_them(tmp_path, docs_repo):
    chat = FakeChat(pieces=('["怎么安装？", "有哪些步骤？", "出错怎么办？"]',))
    client, _, _ = make_client(tmp_path, docs_repo, chat, **LLM)
    with client:
        first = client.get("/sun/suggest", params={"path": "/guides/start"})
        second = client.get("/sun/suggest", params={"path": "/guides/start"})
    assert first.status_code == 200 and first.json() == {"suggestions": ["怎么安装？", "有哪些步骤？", "出错怎么办？"]}
    assert second.json() == first.json()
    assert len(chat.calls) == 1  # 第二次走缓存
    assert "安装步骤" in chat.calls[0][1][1]["content"]


def test_suggest_for_unknown_page_or_unconfigured_chat_is_empty_not_an_error(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo, FakeChat(pieces=('["Q？"]',)), **LLM)
    with client:
        assert client.get("/sun/suggest", params={"path": "/nope"}).json() == {"suggestions": []}
        assert client.get("/sun/suggest").json() == {"suggestions": []}
    (tmp_path / "bare").mkdir()
    bare, _, _ = make_client(tmp_path / "bare", docs_repo)
    with bare:
        assert bare.get("/sun/suggest", params={"path": "/guides/start"}).json() == {"suggestions": []}


def test_suggest_swallows_model_errors_and_does_not_cache_them(tmp_path, docs_repo):
    chat = FakeChat(error=LLMError("模型挂了"))
    client, _, _ = make_client(tmp_path, docs_repo, chat, **LLM)
    with client:
        body = client.get("/sun/suggest", params={"path": "/guides/start"}).json()
        client.get("/sun/suggest", params={"path": "/guides/start"})
    assert body["suggestions"] == [] and "模型挂了" in body["error"]
    assert len(chat.calls) == 2


def test_docs_endpoint_lists_and_filters_documents_with_site_urls(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo)
    with client:
        everything = client.get("/sun/docs").json()["docs"]
        filtered = client.get("/sun/docs", params={"q": "start"}).json()["docs"]
        limited = client.get("/sun/docs", params={"limit": "1"}).json()["docs"]
        bad_limit = client.get("/sun/docs", params={"limit": "x"}).status_code
    assert [d["path"] for d in everything] == ["guides/start.md", "index.mdx"]
    assert everything[0] == {"path": "guides/start.md", "title": "start", "url": site_url("guides/start.md")}
    assert [d["url"] for d in filtered] == [site_url("guides/start.md")]
    assert len(limited) == 1 and bad_limit == 200


def test_chat_with_references_retrieves_those_documents_first_and_names_them(tmp_path, docs_repo):
    chat = FakeChat(pieces=("好",))
    client, _, _ = make_client(tmp_path, docs_repo, chat, **LLM)
    with client:
        resp = client.post(
            "/sun/chat/api",
            json={"question": "无关的问题", "refs": ["/guides/start", "/nope", 5, "/guides/start"]},
        )
    got = events(resp.text)
    sources = [d for n, d in got if n == "sources"][0]["sources"]
    assert sources[0]["path"] == "guides/start.md"
    last = chat.event_calls[0]["messages"][-1]["content"]
    assert "用户特意引用了这些文档：《start》" in last


def test_library_prefix_serves_new_urls_and_rejects_old_ones(tmp_path, docs_repo):
    from sundocs.knowledge import KnowledgeBase
    from sundocs.library import write_prefix_slug
    from sundocs.mcp_server import list_docs, read_doc

    docs_repo.write("guides/start.md", "# Start\n\n安装步骤")
    settings = make_settings(tmp_path, docs_repo.path)
    snap = FileSource(docs_repo.path).scan()
    snap.sync_into(settings.snapshot_dir, prefix="Team_Docs")
    write_prefix_slug(settings.data_dir, "Team_Docs")
    store = StateStore(settings.state_file)
    store.save(State(published_revision=snap.revision))
    index = Index(settings.index_file)
    index.sync(DocSet.from_blobs(snap.files, snap.read).prefixed("Team_Docs"), snap.read)
    app = create_app(
        settings, store, index, Scheduler(engine=None, poll_interval=1), build_mcp(settings.snapshot_dir, store, index)
    )
    client = TestClient(app, client=("testclient", 50000))
    with client:
        assert client.get("/sun/source", params={"path": "/Team_Docs/guides/start"}).status_code == 200
        assert client.get("/sun/source", params={"path": "/guides/start"}).status_code == 404
        hit = client.get("/sun/search", params={"q": "安装"}).json()["hits"][0]
    assert hit["path"] == "Team_Docs/guides/start.md" and hit["url"] == site_url("Team_Docs/guides/start.md")
    kb = KnowledgeBase(settings.snapshot_dir)
    assert [item["path"] for item in kb.list_files()["files"] if item["path"].endswith(".md")] == ["Team_Docs/guides/start.md"]
    assert "安装步骤" in kb.read_file("Team_Docs/guides/start.md")["content"]
    assert "error" in kb.read_file("guides/start.md")
    assert read_doc(store, settings.snapshot_dir, "Team_Docs/guides/start.md")["path"] == "Team_Docs/guides/start.md"
    assert read_doc(store, settings.snapshot_dir, "guides/start.md") == {"error": "not_found"}
    listed = [item["path"] for item in list_docs(store, settings.snapshot_dir)["files"] if item["path"].endswith(".md")]
    assert listed == ["Team_Docs/guides/start.md"]


def test_chat_ignores_malformed_references(tmp_path, docs_repo):
    client, _, _ = make_client(tmp_path, docs_repo, FakeChat(pieces=("好",)), **LLM)
    with client:
        for refs in ("x", {"a": 1}, [None, 3, {}], None):
            resp = client.post("/sun/chat/api", json={"question": "q", "refs": refs})
            assert resp.status_code == 200

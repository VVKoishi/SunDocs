import asyncio

from fakes import FakeEmbedder

from sundocs.docset import DocSet
from sundocs.gitrepo import GitRepo
from sundocs.index import Index
from sundocs.mcp_server import build_mcp, list_docs, read_doc, search_docs
from sundocs.state import State, StateStore


def prepare(tmp_path, docs_repo, embedder=None):
    docs_repo.write("guides/start.mdx", "---\ntitle: 快速开始\n---\n# 安装\n\n安装步骤")
    docs_repo.write("index.mdx", "# Home\n\nwelcome")
    rev = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    store = StateStore(tmp_path / "state.json")
    store.save(State(published_revision=rev))
    index = Index(tmp_path / "i.sqlite", embedder, "emb" if embedder else "")
    index.sync(DocSet.from_repo(repo, rev), repo.read_blob)
    return docs_repo.path, store, index


def test_only_read_only_tools_are_exposed(tmp_path, docs_repo):
    repo, store, index = prepare(tmp_path, docs_repo)
    tools = asyncio.run(build_mcp(repo, store, index).list_tools())
    assert sorted(t.name for t in tools) == ["list_files", "read", "search"]  # 只能检索、列出、读取，没有任何写入类工具


def test_read_doc(tmp_path, docs_repo):
    repo, store, _ = prepare(tmp_path, docs_repo)
    doc = read_doc(store, repo, "guides/start.mdx")
    assert doc["title"] == "快速开始" and "安装步骤" in doc["content"]
    assert read_doc(store, repo, "guides/missing.mdx") == {"error": "not_found"}
    assert read_doc(store, repo, "../secret.md") == {"error": "not_found"}


def test_search_docs_keyword(tmp_path, docs_repo):
    repo, store, index = prepare(tmp_path, docs_repo)
    result = search_docs(index, "安装", 8)
    assert result["mode"] == "keyword" and "warning" not in result
    assert result["results"][0] == {"title": "快速开始", "path": "guides/start.mdx", "heading": "安装", "snippet": "安装步骤"}


def test_search_docs_reports_warning(tmp_path, docs_repo):
    emb = FakeEmbedder()
    repo, store, index = prepare(tmp_path, docs_repo, emb)
    assert search_docs(index, "安装", 8)["mode"] == "hybrid"
    emb.fail_on = "安装"
    result = search_docs(index, "安装", 8)
    assert result["mode"] == "keyword" and "关键词" in result["warning"]


def test_list_docs_lists_everything_in_the_knowledge_base(tmp_path, docs_repo):
    repo, store, _ = prepare(tmp_path, docs_repo)
    listing = list_docs(store, repo)
    assert [f["path"] for f in listing["files"]] == ["guides/start.mdx", "index.mdx"]
    assert list_docs(store, repo, "guides")["total"] == 1
    assert list_docs(store, repo, "../..")["files"] == []


def test_read_doc_reads_any_text_file_but_nothing_outside(tmp_path, docs_repo):
    docs_repo.write("data/config.json", '{"a": 1}')
    (docs_repo.path / "logo.png").write_bytes(b"\x89PNG\xff\xfe")
    repo, store, index = prepare(tmp_path, docs_repo)
    rev = docs_repo.commit()
    store.save(State(published_revision=rev))
    assert read_doc(store, repo, "data/config.json")["content"] == '{"a": 1}'
    assert "二进制" in read_doc(store, repo, "logo.png")["error"]
    for escape in ("../x", "..\\x", "/etc/passwd", "C:/Windows/win.ini", ".git/config"):
        assert read_doc(store, repo, escape) == {"error": "not_found"}, escape


def test_nothing_is_listed_or_readable_before_anything_is_published(tmp_path, docs_repo):
    repo, _, _ = prepare(tmp_path, docs_repo)
    empty = StateStore(tmp_path / "empty.json")
    assert read_doc(empty, repo, "index.mdx") == {"error": "not_found"}
    assert list_docs(empty, repo)["files"] == []

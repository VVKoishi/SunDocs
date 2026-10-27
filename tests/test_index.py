from fakes import FakeEmbedder, FakeReranker

from sundocs.docset import DocSet
from sundocs.gitrepo import GitRepo
from sundocs.index import Index, query_terms

ALL = ["guides/faq.md", "guides/start.mdx", "index.mdx"]


def commit_docs(docs_repo):
    rev = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    return DocSet.from_repo(repo, rev), repo.read_blob


def seed(docs_repo):
    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n欢迎使用 SunDocs")
    docs_repo.write("guides/start.mdx", "---\ntitle: 快速开始\n---\n# 安装\n\n运行安装步骤 setup\n\n# 配置\n\n填写 sundocs.env")
    docs_repo.write("guides/faq.md", "# 常见问题\n\n端口被占用怎么办")


def test_query_terms():
    assert query_terms("Setup 安装步骤 x") == ["setup", "x", "安装", "装步", "步骤"]
    assert query_terms("装") == ["装"]


def test_keyword_only_index_and_search(tmp_path, docs_repo):
    seed(docs_repo)
    index = Index(tmp_path / "i.sqlite")
    report = index.sync(*commit_docs(docs_repo))
    assert report.ok and report.indexed == ALL
    result = index.search("安装步骤")
    assert result.mode == "keyword" and result.warning is None
    top = result.hits[0]
    assert (top.path, top.title, top.heading) == ("guides/start.mdx", "快速开始", "安装")
    assert "运行安装步骤" in top.text
    assert index.stats() == {"documents": 3, "chunks": 4, "embedded": 0, "embedding_model": ""}
    assert index.mode == "keyword"


def test_incremental_update_and_removal(tmp_path, docs_repo):
    seed(docs_repo)
    emb = FakeEmbedder()
    index = Index(tmp_path / "i.sqlite", emb, "emb")
    index.sync(*commit_docs(docs_repo))
    emb.calls.clear()
    docs_repo.write("guides/faq.md", "# 常见问题\n\n端口冲突时修改 SUNDOCS_SITE_PORT")
    docs_repo.delete("index.mdx")
    report = index.sync(*commit_docs(docs_repo))
    assert report.indexed == ["guides/faq.md"] and report.removed == ["index.mdx"]
    assert emb.calls == [("emb", ["faq / 常见问题\n端口冲突时修改 SUNDOCS_SITE_PORT"])]
    assert index.stats()["documents"] == 2
    assert all(hit.path != "index.mdx" for hit in index.search("欢迎").hits)


def test_embedding_failure_keeps_old_chunks_then_recovers(tmp_path, docs_repo):
    seed(docs_repo)
    emb = FakeEmbedder()
    index = Index(tmp_path / "i.sqlite", emb, "emb")
    index.sync(*commit_docs(docs_repo))
    docs_repo.write("guides/faq.md", "# 常见问题\n\n新内容 boom")
    emb.fail_on = "boom"
    report = index.sync(*commit_docs(docs_repo))
    assert not report.ok and list(report.failed) == ["guides/faq.md"]
    assert any("端口被占用" in hit.text for hit in index.search("端口被占用").hits)
    emb.fail_on = None
    assert index.sync(*commit_docs(docs_repo)).indexed == ["guides/faq.md"]


def test_model_change_rebuilds_all(tmp_path, docs_repo):
    seed(docs_repo)
    emb = FakeEmbedder()
    path = tmp_path / "i.sqlite"
    Index(path, emb, "emb-a").sync(*commit_docs(docs_repo))
    docs, read = commit_docs(docs_repo)
    index = Index(path, emb, "emb-b")
    assert index.sync(docs, read).indexed == ALL
    assert index.stats()["embedding_model"] == "emb-b"
    keyword = Index(path)
    assert keyword.sync(docs, read).indexed == ALL
    assert keyword.stats()["embedded"] == 0


def test_hybrid_search(tmp_path, docs_repo):
    seed(docs_repo)
    index = Index(tmp_path / "i.sqlite", FakeEmbedder(), "emb")
    index.sync(*commit_docs(docs_repo))
    result = index.search("运行安装步骤")
    assert result.mode == "hybrid" and result.hits[0].heading == "安装"
    assert result.hits[0].score is not None and -1 <= result.hits[0].score <= 1
    assert index.stats()["embedded"] == 4
    assert index.mode == "hybrid"


def test_query_embedding_failure_falls_back_to_keyword(tmp_path, docs_repo):
    seed(docs_repo)
    emb = FakeEmbedder()
    index = Index(tmp_path / "i.sqlite", emb, "emb")
    index.sync(*commit_docs(docs_repo))
    emb.fail_on = "安装"
    result = index.search("安装")
    assert result.mode == "keyword" and "关键词" in result.warning
    assert result.hits[0].heading == "安装"


def test_rerank_and_rerank_failure(tmp_path, docs_repo):
    seed(docs_repo)
    emb, rr = FakeEmbedder(), FakeReranker()
    path = tmp_path / "i.sqlite"
    index = Index(path, emb, "emb", rr, "rr")
    index.sync(*commit_docs(docs_repo))
    fused = [hit.chunk_id for hit in Index(path, emb, "emb").search("安装 配置").hits]
    result = index.search("安装 配置")
    assert result.reranked and [hit.chunk_id for hit in result.hits] == list(reversed(fused))
    assert rr.calls[0][0] == "rr"
    rr.fail = True
    result = index.search("安装 配置")
    assert not result.reranked and "重排" in result.warning
    assert [hit.chunk_id for hit in result.hits] == fused


def test_keyword_only_skips_embedding_and_rerank(tmp_path, docs_repo):
    seed(docs_repo)
    emb, rr = FakeEmbedder(), FakeReranker()
    index = Index(tmp_path / "i.sqlite", emb, "emb", rr, "rr")
    index.sync(*commit_docs(docs_repo))
    embed_calls = len(emb.calls)
    result = index.search("安装", keyword_only=True)
    assert result.mode == "keyword" and not result.reranked and result.warning is None
    assert result.hits and result.hits[0].heading == "安装"
    assert len(emb.calls) == embed_calls and rr.calls == []


def test_per_document_keeps_only_a_few_chunks_from_the_same_file(tmp_path, docs_repo):
    docs_repo.write("many.md", "\n\n".join(f"# 节{i}\n\n端口说明 {i}" for i in range(12)))
    docs_repo.write("other.md", "# 另一篇\n\n端口说明 另一篇")
    index = Index(tmp_path / "i.sqlite")
    index.sync(*commit_docs(docs_repo))
    hits = index.search("端口", 8, per_document=2).hits
    assert len(hits) <= 4
    assert sum(hit.path == "many.md" for hit in hits) <= 2
    assert len({(hit.path, hit.heading) for hit in hits}) == len(hits)
    assert any(hit.path == "other.md" for hit in hits)


def test_limit_above_candidate_count_returns_more_hits(tmp_path, docs_repo):
    docs_repo.write("many.md", "\n\n".join(f"# 节{i}\n\n端口说明 {i}" for i in range(30)))
    index = Index(tmp_path / "i.sqlite", FakeEmbedder(), "emb")
    index.sync(*commit_docs(docs_repo))
    assert len(index.search("端口", 8).hits) == 8
    assert len(index.search("端口", 30).hits) == 30


def test_embedder_without_vectors_warns_keyword_only(tmp_path, docs_repo):
    seed(docs_repo)
    path = tmp_path / "i.sqlite"
    Index(path).sync(*commit_docs(docs_repo))
    emb = FakeEmbedder()
    result = Index(path, emb, "emb").search("安装")
    assert result.mode == "keyword"
    assert result.warning == "向量索引尚未建立，本次只用关键词检索"
    assert result.hits[0].heading == "安装"
    assert emb.calls == []


def test_page_chunks(tmp_path, docs_repo):
    seed(docs_repo)
    index = Index(tmp_path / "i.sqlite")
    index.sync(*commit_docs(docs_repo))
    hits = index.page_chunks("guides/start.mdx", 2)
    assert [hit.heading for hit in hits] == ["安装", "配置"] and hits[0].title == "快速开始"
    assert index.page_chunks("missing.md", 2) == []


def test_embedding_requests_never_exceed_ten_texts(tmp_path, docs_repo):
    # 常见的嵌入服务（如百炼 text-embedding-v4）单次最多 10 条
    docs_repo.write("long.md", "\n\n".join(f"# 章节{n}\n\n第 {n} 章的内容" for n in range(25)))
    emb = FakeEmbedder()
    index = Index(tmp_path / "i.sqlite", emb, "emb")
    assert index.sync(*commit_docs(docs_repo)).ok
    assert sum(len(texts) for _, texts in emb.calls) >= 25
    assert max(len(texts) for _, texts in emb.calls) <= 10


def test_list_documents_filters_by_every_term_in_title_or_path(tmp_path, docs_repo):
    seed(docs_repo)
    index = Index(tmp_path / "i.sqlite")
    index.sync(*commit_docs(docs_repo))
    assert [d["path"] for d in index.list_documents()] == ["guides/faq.md", "guides/start.mdx", "index.mdx"]
    assert index.list_documents()[1] == {"path": "guides/start.mdx", "title": "快速开始"}
    assert [d["path"] for d in index.list_documents("快速")] == ["guides/start.mdx"]
    assert [d["path"] for d in index.list_documents("GUIDES start")] == ["guides/start.mdx"]
    assert index.list_documents("没有这个") == []
    assert len(index.list_documents(limit=2)) == 2

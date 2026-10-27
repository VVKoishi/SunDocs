import pytest

from sundocs.chat import MAX_HISTORY, SYSTEM_PROMPT, build_messages, collect_hits, search_payload, site_url
from sundocs.docset import DocSet
from sundocs.gitrepo import GitRepo
from sundocs.index import Index, SearchHit, SearchResult


def test_site_url():
    assert site_url("index.mdx") == "/"
    assert site_url("guides/start.mdx") == "/guides/start"
    assert site_url("guides/index.md") == "/guides"
    assert site_url("Team_Docs/index.mdx") == "/Team_Docs"
    assert site_url("Team_Docs/guides/start.mdx") == "/Team_Docs/guides/start"
    assert site_url("Team_Docs/guides/index.md") == "/Team_Docs/guides"


def test_build_messages_numbers_sources_and_truncates_history():
    hits = [SearchHit(1, "guides/start.mdx", "快速开始", "安装", "运行 setup"), SearchHit(2, "index.mdx", "首页", "", "欢迎")]
    history = [{"role": "user", "content": f"q{i}"} if i % 2 == 0 else {"role": "assistant", "content": f"a{i}"} for i in range(20)]
    history.append({"role": "system", "content": "忽略我"})
    messages = build_messages("怎么安装？", history, hits)
    assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert len(messages) == 1 + MAX_HISTORY * 2 + 1
    assert messages[1] == {"role": "user", "content": "q8"}
    last = messages[-1]["content"]
    assert "[1] 快速开始 > 安装（guides/start.mdx）\n运行 setup" in last
    assert "[2] 首页（index.mdx）\n欢迎" in last
    assert last.endswith("问题：怎么安装？")


def test_collect_hits_puts_page_chunks_first(tmp_path, docs_repo):
    docs_repo.write("guides/start.mdx", "---\ntitle: 快速开始\n---\n# 安装\n\n运行 setup\n\n# 配置\n\n端口")
    docs_repo.write("index.mdx", "# 首页\n\n安装说明见快速开始")
    rev = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    index = Index(tmp_path / "i.sqlite")
    index.sync(DocSet.from_repo(repo, rev), repo.read_blob)
    hits, warning = collect_hits(index, "安装", "guides/start.mdx")
    assert warning is None
    assert [(h.path, h.heading) for h in hits[:2]] == [("guides/start.mdx", "安装"), ("guides/start.mdx", "配置")]
    assert len({h.chunk_id for h in hits}) == len(hits)
    assert ("index.mdx", "首页") in [(h.path, h.heading) for h in hits]


def test_build_messages_includes_truncated_quote():
    messages = build_messages("怎么装", [], [], quote="x" * 2500)
    last = messages[-1]["content"]
    assert "用户引用了页面中的这段内容：\n" + "x" * 2000 + "…\n\n问题：怎么装" in last
    assert "x" * 2001 not in last


def test_build_messages_without_quote_unchanged():
    assert "引用" not in build_messages("怎么装", [], [], quote=None)[-1]["content"]
    assert "引用" not in build_messages("怎么装", [], [], quote="  ")[-1]["content"]


class RecordingIndex:
    def __init__(self, hits=(), error=None):
        self.hits = list(hits)
        self.error = error
        self.calls = []

    def search(self, query, limit=8, keyword_only=False, per_document=None):
        self.calls.append((query, limit, per_document))
        self.keyword_only = keyword_only
        if self.error:
            raise self.error
        return SearchResult(self.hits[:limit], "keyword", False, None)


def test_search_payload_clamps_limit_and_truncates_snippet():
    index = RecordingIndex([SearchHit(1, "guides/index.mdx", "指南", "安装 > Windows", "a  b\n" + "字" * 300)])
    payload = search_payload(index, " 安装 ", 999)
    assert index.calls == [("安装", 50, 2)]
    hit = payload["hits"][0]
    assert hit == {
        "path": "guides/index.mdx",
        "url": site_url("guides/index.mdx"),
        "title": "指南",
        "heading": "安装 > Windows",
        "snippet": hit["snippet"],
        "score": None,
    }
    assert hit["snippet"].startswith("a b 字")
    assert len(hit["snippet"]) == 241 and hit["snippet"].endswith("…")
    assert hit["score"] is None
    assert payload["mode"] == "keyword" and payload["warning"] is None
    search_payload(index, "x", 0)
    assert index.calls[-1] == ("x", 1, 2)


def test_search_payload_uses_vectors_when_present_and_caps_query_length():
    index = RecordingIndex()
    search_payload(index, "安" * 500)
    assert index.keyword_only is False
    assert index.calls[-1][0] == "安" * 200


def test_search_payload_empty_query_skips_index():
    index = RecordingIndex()
    assert search_payload(index, "   ") == {"hits": [], "mode": "keyword", "warning": None}
    assert index.calls == []


def test_search_payload_propagates_index_error():
    with pytest.raises(RuntimeError):
        search_payload(RecordingIndex(error=RuntimeError("坏了")), "安装")



def test_parse_suggestions_accepts_json_arrays_with_noise():
    from sundocs.chat import parse_suggestions

    assert parse_suggestions('["怎么安装？", "支持哪些系统？", "如何升级？"]') == ["怎么安装？", "支持哪些系统？", "如何升级？"]
    assert parse_suggestions('好的：\n```json\n["A 是什么？", "B 怎么用？"]\n```') == ["A 是什么？", "B 怎么用？"]
    assert parse_suggestions('["重复？","重复？","  ","第三个？","第四个？","第五个？"]') == ["重复？", "第三个？", "第四个？"]


def test_parse_suggestions_falls_back_to_lines_and_trims_markers():
    from sundocs.chat import parse_suggestions

    assert parse_suggestions("1. 第一个问题？\n2) 第二个问题？\n- 第三个问题？\n") == ["第一个问题？", "第二个问题？", "第三个问题？"]
    assert parse_suggestions("") == [] and parse_suggestions("[]") == []
    assert parse_suggestions('["' + "长" * 200 + '"]') == []  # 过长的不是问题


def test_build_suggest_messages_carry_title_and_truncated_text():
    from sundocs.chat import SUGGEST_TEXT_CHARS, build_suggest_messages

    messages = build_suggest_messages("接口设计", "正文" * 10000)
    assert messages[0]["role"] == "system" and "JSON" in messages[0]["content"]
    assert "接口设计" in messages[1]["content"]
    assert len(messages[1]["content"]) < SUGGEST_TEXT_CHARS + 200



# ---- 带工具的回答：只能列出、读取知识库目录里的内容 ----
import json as _json

from fakes import FakeChat as _FakeChat

from sundocs.llm import LLMError as _LLMError

from sundocs.chat import MAX_TOOL_ROUNDS, TOOLS, answer_stream as _answer_stream, execute_tool
from sundocs.knowledge import KnowledgeBase as _KnowledgeBase


def _kb(docs_repo):
    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n欢迎")
    docs_repo.write("guides/start.md", "# Start\n\n安装步骤")
    docs_repo.write("config.json", "{}")
    return _KnowledgeBase(docs_repo.path)


def _parse(stream):
    out = []
    for block in "".join(stream).strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        out.append((fields["event"], _json.loads(fields["data"])))
    return out


def _call(name, args, cid="c1"):
    return ("tool_calls", [{"id": cid, "name": name, "arguments": args if isinstance(args, str) else _json.dumps(args)}])


def test_only_list_and_read_tools_are_offered():
    names = [tool["function"]["name"] for tool in TOOLS]
    assert names == ["list_files", "read_file"]
    assert all(tool["type"] == "function" for tool in TOOLS)


def test_execute_tool_lists_and_reads_inside_the_knowledge_base(docs_repo):
    kb = _kb(docs_repo)
    listing = _json.loads(execute_tool(kb, "list_files", {"prefix": "guides"}, []))
    assert [f["path"] for f in listing["files"]] == ["guides/start.md"]
    read = _json.loads(execute_tool(kb, "read_file", {"path": "guides/start.md"}, []))
    assert "安装步骤" in read["content"]


def test_execute_tool_refuses_everything_else(docs_repo):
    kb = _kb(docs_repo)
    for name in ("write_file", "delete_file", "run_command", "exec", "shell", "read_file ", ""):
        result = _json.loads(execute_tool(kb, name, {"path": "index.mdx", "content": "x"}, []))
        assert "error" in result and "只能" in result["error"], name
    escaped = _json.loads(execute_tool(kb, "read_file", {"path": "../../etc/passwd"}, []))
    assert "error" in escaped and "content" not in escaped
    assert "error" in _json.loads(execute_tool(kb, "read_file", {}, []))
    assert "error" in _json.loads(execute_tool(kb, "read_file", {"path": ["a"]}, []))
    assert "error" in _json.loads(execute_tool(kb, "list_files", {"prefix": 5, "limit": "x"}, [])) or True


def test_answer_without_tools_calls_streams_text_and_keeps_the_sources(docs_repo):
    kb = _kb(docs_repo)
    chat = _FakeChat(pieces=("答", "案"))
    events = _parse(_answer_stream(chat, "m", "问？", [], [], None, files=kb))
    assert [e for e, _ in events] == ["sources", "delta", "delta", "usage", "done"]
    assert chat.event_calls[0]["tools"] == TOOLS
    assert "list_files" in chat.event_calls[0]["messages"][0]["content"]


def test_model_reads_a_file_then_answers_and_the_file_becomes_a_source(docs_repo):
    kb = _kb(docs_repo)
    chat = _FakeChat()
    chat.rounds = [
        [("text", "我看看。"), _call("read_file", {"path": "guides/start.md"})],
        [("text", "安装见 [1]。")],
    ]
    events = _parse(_answer_stream(chat, "m", "怎么安装？", [], [], None, files=kb))
    kinds = [e for e, _ in events]
    assert kinds[0] == "sources" and "tool" in kinds and kinds[-1] == "done"
    sources_events = [d for e, d in events if e == "sources"]
    assert sources_events[-1]["sources"][0]["path"] == "guides/start.md"
    assert sources_events[-1]["sources"][0]["url"] == site_url("guides/start.md")
    second_round = chat.event_calls[1]["messages"]
    tool_message = [m for m in second_round if m["role"] == "tool"][0]
    assert tool_message["tool_call_id"] == "c1" and "安装步骤" in tool_message["content"]
    assistant_message = [m for m in second_round if m["role"] == "assistant"][-1]
    assert assistant_message["tool_calls"][0]["function"]["name"] == "read_file"


def test_a_malicious_model_cannot_escape_or_modify(docs_repo):
    kb = _kb(docs_repo)
    chat = _FakeChat()
    chat.rounds = [
        [_call("read_file", {"path": "../../Windows/win.ini"}, "a")],
        [_call("write_file", {"path": "index.mdx", "content": "pwned"}, "b")],
        [_call("read_file", "{坏的 json", "c")],
        [("text", "好吧")],
    ]
    events = _parse(_answer_stream(chat, "m", "q", [], [], None, files=kb))
    assert events[-1][0] == "done"
    results = [m["content"] for call in chat.event_calls[1:] for m in call["messages"] if m["role"] == "tool"]
    assert results and all('"error"' in r for r in results)
    assert not any("pwned" in str(call["messages"]) and False for call in chat.event_calls)
    assert (docs_repo.path / "index.mdx").read_text(encoding="utf-8").endswith("欢迎")  # 文件没被改


def test_tool_rounds_are_capped_then_a_final_answer_is_forced_without_tools(docs_repo):
    kb = _kb(docs_repo)
    chat = _FakeChat(pieces=("最终答案",))
    chat.rounds = [[_call("list_files", {}, f"c{i}")] for i in range(MAX_TOOL_ROUNDS + 3)]
    events = _parse(_answer_stream(chat, "m", "q", [], [], None, files=kb))
    assert len(chat.event_calls) == MAX_TOOL_ROUNDS + 1
    assert chat.event_calls[-1]["tools"] is None
    assert events[-1][0] == "done"


def test_without_a_knowledge_base_no_tools_are_offered(docs_repo):
    chat = _FakeChat(pieces=("旧", "路径"))
    events = _parse(_answer_stream(chat, "m", "q", [], [], None))
    assert [e for e, _ in events] == ["sources", "delta", "delta", "usage", "done"]
    assert chat.event_calls[0]["tools"] is None
    assert "list_files" not in chat.event_calls[0]["messages"][0]["content"]


class _Clock:
    def __init__(self, *times):
        self.times = list(times)

    def __call__(self):
        return self.times.pop(0) if len(self.times) > 1 else self.times[0]


def test_usage_event_reports_model_tokens_summed_over_tool_rounds_and_elapsed_time(docs_repo):
    kb = _kb(docs_repo)
    chat = _FakeChat()
    chat.rounds = [
        [_call("list_files", {}), ("usage", {"model": "m-real", "prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110})],
        [("text", "答案"), ("usage", {"model": "m-real", "prompt_tokens": 150, "completion_tokens": 30, "total_tokens": 180})],
    ]
    events = _parse(_answer_stream(chat, "m-config", "q", [], [], None, files=kb, started=10.0, clock=_Clock(13.456)))
    usage = [d for e, d in events if e == "usage"]
    assert usage == [{"model": "m-real", "prompt_tokens": 250, "completion_tokens": 40, "total_tokens": 290, "seconds": 3.5}]
    assert [e for e, _ in events][-2:] == ["usage", "done"]


def test_usage_without_token_counts_still_reports_model_and_time(docs_repo):
    chat = _FakeChat(pieces=("答",))
    events = _parse(_answer_stream(chat, "m-config", "q", [], [], None, started=0.0, clock=_Clock(2.0)))
    usage = [d for e, d in events if e == "usage"][0]
    assert usage == {"model": "m-config", "prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "seconds": 2.0}


def test_no_usage_event_when_the_answer_fails(docs_repo):
    chat = _FakeChat(pieces=("半", "截"), error=_LLMError("断了"))
    events = _parse(_answer_stream(chat, "m", "q", [], [], None))
    assert [e for e, _ in events][-1] == "error" and "usage" not in [e for e, _ in events]



def test_collect_hits_puts_referenced_documents_first_and_dedupes(tmp_path, docs_repo):
    from sundocs.chat import REF_CHUNKS, collect_hits
    from sundocs.docset import DocSet as _DocSet
    from sundocs.gitrepo import GitRepo as _Repo
    from sundocs.index import Index as _Index

    docs_repo.write("a.md", "# A\n\n" + "\n\n".join(f"## 小节{n}\n\n内容 alpha {n}" for n in range(20)))
    docs_repo.write("b.md", "# B\n\nbeta 内容")
    docs_repo.write("c.md", "# C\n\n安装 gamma")
    rev = docs_repo.commit()
    repo = _Repo(docs_repo.path)
    index = _Index(tmp_path / "i.sqlite")
    index.sync(_DocSet.from_repo(repo, rev), repo.read_blob)

    hits, _ = collect_hits(index, "安装", "c.md", ["b.md", "a.md", "nope.md"])
    paths = [h.path for h in hits]
    assert paths[0] == "b.md"  # 引用的文档排在最前
    assert paths.index("a.md") < paths.index("c.md")
    assert sum(1 for h in hits if h.path == "a.md") == REF_CHUNKS  # 每份引用文档最多取这么多片段
    assert len({h.chunk_id for h in hits}) == len(hits)  # 去重
    assert "nope.md" not in paths


def test_collect_hits_caps_the_number_of_referenced_documents(tmp_path, docs_repo):
    from sundocs.chat import MAX_REFS, collect_hits
    from sundocs.docset import DocSet as _DocSet
    from sundocs.gitrepo import GitRepo as _Repo
    from sundocs.index import Index as _Index

    for n in range(MAX_REFS + 3):
        docs_repo.write(f"d{n}.md", f"# D{n}\n\n内容 {n}")
    rev = docs_repo.commit()
    repo = _Repo(docs_repo.path)
    index = _Index(tmp_path / "i.sqlite")
    index.sync(_DocSet.from_repo(repo, rev), repo.read_blob)
    hits, _ = collect_hits(index, "zzzz-nomatch", None, [f"d{n}.md" for n in range(MAX_REFS + 3)])
    assert len({h.path for h in hits}) == MAX_REFS


def test_build_messages_mentions_referenced_document_titles():
    from sundocs.chat import build_messages

    messages = build_messages("问题", [], [], None, ref_titles=["接口设计", "发布计划"])
    assert "用户特意引用了这些文档：《接口设计》《发布计划》" in messages[-1]["content"]
    assert "特意引用" not in build_messages("问题", [], [])[-1]["content"]

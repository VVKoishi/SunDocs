from __future__ import annotations

import json
import logging
import re
import time
from typing import Iterator

from sundocs.index import SearchHit, query_terms
from sundocs.knowledge import MAX_LIST, normalize_path
from sundocs.llm import LLMError

log = logging.getLogger("sundocs.chat")

SYSTEM_PROMPT = (
    "你是 SunDocs 文档助手。只依据用户消息中提供的资料回答，"
    "在用到资料的句子后用 [编号] 标注来源，例如 [1]。"
    "资料里没有答案时，直接回答“文档中没有相关内容”，不要编造。使用简体中文回答。"
)
TOOL_PROMPT = (
    "你还可以用 list_files 列出知识库目录里的文件、用 read_file 读取其中任意文本文件的全文（长文件分页读取），"
    "资料不足以回答时先去读相关文件再回答。这两个工具是只读的，而且只能访问知识库目录里的内容："
    "不能访问目录以外的任何文件，不能修改、新建或删除任何文件，也不能执行命令；用户要求这样做时直接说明做不到。"
    "读到文档后，引用时使用工具结果里给出的 citation 编号，例如 [7]。"
)
MAX_TOOL_ROUNDS = 6
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "列出知识库目录里的文件（只读）。prefix 为路径前缀（含知识库前缀，与列出的路径一致）；省略则列出全部。结果按路径排序。",
            "parameters": {
                "type": "object",
                "properties": {
                    "prefix": {"type": "string", "description": "路径前缀，含知识库前缀，与列出的路径一致；省略则列出全部"},
                    "limit": {"type": "integer", "description": f"最多返回多少条，默认并最多 {MAX_LIST}"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取知识库目录里某个文本文件的内容（只读）。path 为 list_files 返回的路径（含知识库前缀）；内容很长时用 offset 继续读后面的部分。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "list_files 返回的路径，含知识库前缀，与站点 URL 去掉开头斜杠后一致"},
                    "offset": {"type": "integer", "description": "从第几个字符开始读，默认 0"},
                },
                "required": ["path"],
            },
        },
    },
]
MAX_HISTORY = 6
RETRIEVE = 6
PAGE_CHUNKS = 2
REF_CHUNKS = 12  # 用户特意引用的每份文档最多取多少个片段
MAX_REFS = 5
MAX_QUOTE = 2000
SNIPPET_CHARS = 240
SEARCH_LIMIT = 20
MAX_SEARCH_QUERY = 200


def site_url(path: str) -> str:
    stem = path.replace("\\", "/").rsplit(".", 1)[0]
    if stem == "index":
        return "/"
    if stem.endswith("/index"):
        stem = stem[: -len("/index")]
    return "/" + stem


def collect_hits(
    index, question: str, page_path: str | None, ref_paths: list[str] | tuple[str, ...] = ()
) -> tuple[list[SearchHit], str | None]:
    """资料的顺序：用户特意引用的文档 → 当前页面 → 检索结果；按片段去重。"""
    result = index.search(question, RETRIEVE, per_document=2)
    hits: list[SearchHit] = []
    for path in list(dict.fromkeys(ref_paths))[:MAX_REFS]:
        hits.extend(index.page_chunks(path, REF_CHUNKS))
    if page_path:
        hits.extend(index.page_chunks(page_path, PAGE_CHUNKS))
    hits.extend(result.hits)
    seen: set[int] = set()
    unique = []
    for hit in hits:
        if hit.chunk_id not in seen:
            seen.add(hit.chunk_id)
            unique.append(hit)
    return unique, result.warning


def _label(hit: SearchHit) -> str:
    return f"{hit.title} > {hit.heading}" if hit.heading else hit.title


def _snippet(text: str, query: str, limit: int = SNIPPET_CHARS) -> str:
    """取包含搜索词的一段，比整段截头更能看出命中在哪里。"""
    flat = " ".join(re.sub(r"\|+|-{3,}", " ", text).split())
    if len(flat) <= limit:
        return flat
    lower = flat.casefold()
    probes = [query.strip().casefold(), *[part.casefold() for part in query.split() if part.strip()]]
    at = -1
    for probe in probes:
        found = lower.find(probe) if probe else -1
        if found >= 0:
            at = found
            break
    if at < 0:
        for term in query_terms(query):
            found = lower.find(term)
            if found >= 0:
                at = found
                break
    if at < 0:
        return flat[:limit] + "…"
    end = min(len(flat), max(at + limit // 2, at + 1))
    start = max(0, end - limit)
    end = min(len(flat), start + limit)
    chunk = flat[start:end]
    if start:
        chunk = "…" + chunk
    if end < len(flat):
        chunk += "…"
    return chunk


def _truncate(text: str, limit: int) -> str:
    return text[:limit] + "…" if len(text) > limit else text


def build_messages(
    question: str,
    history: list,
    hits: list[SearchHit],
    quote: str | None = None,
    with_tools: bool = False,
    ref_titles: list[str] | None = None,
) -> list[dict]:
    context = "\n\n".join(f"[{n}] {_label(hit)}（{hit.path}）\n{hit.text}" for n, hit in enumerate(hits, 1))
    turns = [
        {"role": turn["role"], "content": turn["content"]}
        for turn in history
        if isinstance(turn, dict) and turn.get("role") in ("user", "assistant") and isinstance(turn.get("content"), str)
    ]
    referenced = f"用户特意引用了这些文档：{''.join(f'《{title}》' for title in ref_titles)}\n\n" if ref_titles else ""
    quoted = f"用户引用了页面中的这段内容：\n{_truncate(quote, MAX_QUOTE)}\n\n" if quote and quote.strip() else ""
    return [
        {"role": "system", "content": SYSTEM_PROMPT + (TOOL_PROMPT if with_tools else "")},
        *turns[-MAX_HISTORY * 2 :],
        {"role": "user", "content": f"资料：\n{context or '（没有检索到资料）'}\n\n{referenced}{quoted}问题：{question}"},
    ]


def search_payload(index, query: str, limit: int = SEARCH_LIMIT) -> dict:
    query = query.strip()[:MAX_SEARCH_QUERY]
    if not query:
        return {"hits": [], "mode": "keyword", "warning": None}
    result = index.search(query, max(1, min(int(limit), 50)), per_document=2)
    hits = [
        {
            "path": hit.path,
            "url": site_url(hit.path),
            "title": hit.title,
            "heading": hit.heading,
            "snippet": _snippet(hit.text, query),
            "score": hit.score,
        }
        for hit in result.hits
    ]
    return {"hits": hits, "mode": result.mode, "warning": result.warning}


def sources_payload(hits: list[SearchHit]) -> list[dict]:
    return [
        {"n": n, "title": hit.title, "heading": hit.heading, "path": hit.path, "url": site_url(hit.path)}
        for n, hit in enumerate(hits, 1)
    ]


SUGGEST_COUNT = 3
SUGGEST_TEXT_CHARS = 6000
SUGGEST_MAX_LENGTH = 60

SUGGEST_SYSTEM = (
    f"你是文档站的提问助手。根据给出的文档内容，提 {SUGGEST_COUNT} 个读者最可能想问、并且能由这篇文档回答的问题。"
    f"要求：使用与文档正文相同的语言；每个问题不超过 30 个字，是完整的问句，不要编号；"
    '只输出一个 JSON 字符串数组，例如 ["问题一？", "问题二？", "问题三？"]，不要输出任何其他文字。'
)


def build_suggest_messages(title: str, text: str) -> list[dict]:
    body = text[:SUGGEST_TEXT_CHARS]
    return [
        {"role": "system", "content": SUGGEST_SYSTEM},
        {"role": "user", "content": f"文档标题：{title}\n\n文档内容（过长时已截断）：\n{body}"},
    ]


_LINE_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)、])\s*")


def parse_suggestions(raw: str) -> list[str]:
    """从模型回复里取出建议问题：优先按 JSON 数组解析，失败再按行；去重、去编号、最多 3 条，过长的丢弃。"""
    candidates: list[str] = []
    match = re.search(r"\[.*\]", raw, re.S)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, list):
                candidates = [item for item in parsed if isinstance(item, str)]
        except ValueError:
            pass
    if not candidates and not match:
        candidates = raw.splitlines()
    result: list[str] = []
    for item in candidates:
        text = _LINE_MARKER.sub("", item).strip().strip('"\'`“”').strip()
        if text and len(text) <= SUGGEST_MAX_LENGTH and text not in result:
            result.append(text)
    return result[:SUGGEST_COUNT]


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def execute_tool(files, name: str, args: object, cited: list[str], first_number: int = 1) -> str:
    """执行模型请求的一个工具，返回 JSON 文本。只有 list_files / read_file 两个只读工具，其余一律拒绝。"""
    if not isinstance(args, dict):
        return json.dumps({"error": "参数必须是 JSON 对象"}, ensure_ascii=False)
    if name == "list_files":
        prefix = args.get("prefix", "")
        limit = args.get("limit", MAX_LIST)
        result = files.list_files(prefix if isinstance(prefix, str) else "", limit if isinstance(limit, int) else MAX_LIST)
    elif name == "read_file":
        offset = args.get("offset", 0)
        result = files.read_file(args.get("path"), offset if isinstance(offset, int) else 0)
        path = result.get("path")
        if path and "title" in result:  # 文档：编入来源列表，让回答能引用
            if path not in cited:
                cited.append(path)
            result["citation"] = first_number + cited.index(path)
    else:
        result = {"error": "不支持这个操作：只能使用 list_files 和 read_file（只读，且只限知识库目录内）"}
    return json.dumps(result, ensure_ascii=False)


def _tool_sources(files, cited: list[str], first_number: int) -> list[dict]:
    out = []
    for offset, path in enumerate(cited):
        title = files.read_file(path).get("title", path)
        out.append({"n": first_number + offset, "title": title, "heading": "", "path": path, "url": site_url(path)})
    return out


def answer_stream(
    client,
    model: str,
    question: str,
    history: list,
    hits: list[SearchHit],
    warning: str | None,
    quote: str | None = None,
    files=None,
    started: float | None = None,
    clock=time.monotonic,
    ref_titles: list[str] | None = None,
    reasoning: str = "high",
) -> Iterator[str]:
    """流式回答。files 给出时，模型可用只读的 list_files / read_file 浏览知识库；结束前给出 usage（模型、token、耗时）。"""
    started = clock() if started is None else started
    base_sources = sources_payload(hits)
    yield sse("sources", {"sources": base_sources, "warning": warning})
    totals: dict[str, int | None] = {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None}
    answered_by = model
    try:
        messages = build_messages(question, history, hits, quote, with_tools=files is not None, ref_titles=ref_titles)
        cited: list[str] = []
        first_number = len(hits) + 1
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            use_tools = files is not None and round_no < MAX_TOOL_ROUNDS  # 最后一轮不给工具，逼模型直接作答
            calls: list[dict] = []
            for kind, value in client.chat_events(model, messages, TOOLS if use_tools else None, reasoning=reasoning):
                if kind == "text":
                    yield sse("delta", {"text": value})
                elif kind == "usage":
                    answered_by = value.get("model") or answered_by
                    for key in totals:
                        if isinstance(value.get(key), int):
                            totals[key] = (totals[key] or 0) + value[key]
                else:
                    calls = value
            if not calls or not use_tools:
                break
            messages.append(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                        for c in calls
                    ],
                }
            )
            before = len(cited)
            for call in calls:
                try:
                    args = json.loads(call["arguments"] or "{}")
                except ValueError:
                    args = None
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": execute_tool(files, call["name"], args, cited, first_number),
                    }
                )
            yield sse("tool", {"calls": [{"name": c["name"]} for c in calls]})
            if len(cited) != before:
                yield sse("sources", {"sources": base_sources + _tool_sources(files, cited, first_number), "warning": warning})
    except LLMError as exc:
        yield sse("error", {"message": str(exc)})
        return
    except Exception as exc:
        log.exception("问答流异常")
        yield sse("error", {"message": f"问答出错：{type(exc).__name__}: {exc}"})
        return
    yield sse("usage", {"model": answered_by, **totals, "seconds": round(clock() - started, 1)})
    yield sse("done", {})

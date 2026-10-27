import json

import httpx
import pytest

from sundocs.llm import LLMClient, LLMError


def make(handler):
    return LLMClient("http://llm.test/v1", "k", transport=httpx.MockTransport(handler))


def test_embed_sorts_by_index_and_sends_auth():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": [{"index": 1, "embedding": [0.2]}, {"index": 0, "embedding": [0.1]}]})

    assert make(handler).embed("emb", ["a", "b"]) == [[0.1], [0.2]]
    assert seen == {
        "url": "http://llm.test/v1/embeddings",
        "auth": "Bearer k",
        "body": {"model": "emb", "input": ["a", "b"]},
    }


def test_embed_count_mismatch_and_http_error():
    def short(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}]})

    with pytest.raises(LLMError, match="期望 2"):
        make(short).embed("emb", ["a", "b"])

    def denied(request):
        return httpx.Response(401, text="invalid api key")

    with pytest.raises(LLMError, match="401"):
        make(denied).embed("emb", ["a"])


def test_connection_error():
    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMError, match="无法连接模型接口"):
        make(down).embed("emb", ["a"])


def test_rerank_orders_by_score():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"results": [
            {"index": 0, "relevance_score": 0.1},
            {"index": 2, "relevance_score": 0.9},
            {"index": 1, "relevance_score": 0.5},
        ]})

    assert make(handler).rerank("rr", "q", ["a", "b", "c"]) == [2, 1, 0]
    assert seen == {"url": "http://llm.test/v1/rerank", "body": {"model": "rr", "query": "q", "documents": ["a", "b", "c"]}}

    def score_style(request):
        return httpx.Response(200, json={"results": [{"index": 0, "score": 0.2}, {"index": 1, "score": 0.8}]})

    assert make(score_style).rerank("rr", "q", ["a", "b"]) == [1, 0]


def test_chat_stream_parses_sse():
    seen = {}
    body = (
        'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"你"}}]}\n\n'
        ": keep-alive\n\n"
        'data: {"choices":[{"delta":{"content":"好"}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=body.encode("utf-8"), headers={"content-type": "text/event-stream"})

    messages = [{"role": "user", "content": "hi"}]
    assert list(make(handler).chat_stream("chat", messages)) == ["你", "好"]
    assert seen == {"url": "http://llm.test/v1/chat/completions", "body": {"model": "chat", "messages": messages, "stream": True}}


def test_chat_stream_error_status():
    def handler(request):
        return httpx.Response(500, text="boom")

    with pytest.raises(LLMError, match="500"):
        list(make(handler).chat_stream("chat", []))


@pytest.mark.parametrize("payload", [
    [{"index": 0, "embedding": [0.1]}],
    {"data": [{"index": 0}]},
    {"data": [{"index": 0, "embedding": [0.1, "x"]}]},
    {"data": [{"index": 0, "embedding": [True]}]},
    {"data": ["oops"]},
    {"data": [{"index": 0, "embedding": [0.1]}, {"index": 1, "embedding": [0.1, 0.2]}]},
])
def test_embed_malformed_response(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    texts = ["a", "b"] if isinstance(payload, dict) and len(payload["data"]) == 2 else ["a"]
    with pytest.raises(LLMError, match="格式不符"):
        make(handler).embed("emb", texts)


@pytest.mark.parametrize("payload", [
    {"results": [{"index": "0", "relevance_score": 0.5}]},
    {"results": [{"relevance_score": 0.5}]},
    {"results": [{"index": 0, "relevance_score": "high"}]},
    [{"index": 0, "relevance_score": 0.5}],
])
def test_rerank_malformed_response(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    with pytest.raises(LLMError, match="格式不符"):
        make(handler).rerank("rr", "q", ["a"])


def test_non_json_body():
    def handler(request):
        return httpx.Response(200, text="<html>")

    with pytest.raises(LLMError, match="不是 JSON"):
        make(handler).embed("emb", ["a"])
    with pytest.raises(LLMError, match="不是 JSON"):
        make(handler).rerank("rr", "q", ["a"])


def test_no_auth_header_without_key():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]})

    LLMClient("http://llm.test/v1", "", transport=httpx.MockTransport(handler)).embed("emb", ["a"])
    assert seen["auth"] is None


def test_embed_blocks_format_wraps_each_text_in_a_content_block():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}, {"index": 1, "embedding": [0.2]}]})

    client = LLMClient("http://llm.test/v1", "k", transport=httpx.MockTransport(handler), embedding_blocks=True)
    assert client.embed("emb", ["你好", "世界"]) == [[0.1], [0.2]]
    assert seen["body"] == {
        "model": "emb",
        "input": [{"type": "text", "text": "你好"}, {"type": "text", "text": "世界"}],
    }


def test_complete_returns_the_message_content_without_streaming():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "你好"}}]})

    assert make(handler).complete("chat", [{"role": "user", "content": "hi"}]) == "你好"
    assert seen["url"] == "http://llm.test/v1/chat/completions"
    assert seen["body"] == {"model": "chat", "messages": [{"role": "user", "content": "hi"}], "stream": False}


def test_complete_rejects_unexpected_shapes_and_http_errors():
    with pytest.raises(LLMError):
        make(lambda r: httpx.Response(200, json={"choices": []})).complete("chat", [])
    with pytest.raises(LLMError):
        make(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": None}}]})).complete("chat", [])
    with pytest.raises(LLMError, match="500"):
        make(lambda r: httpx.Response(500, text="boom")).complete("chat", [])


def sse_response(chunks):
    body = "".join(f"data: {c}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode("utf-8"), headers={"content-type": "text/event-stream"})


def test_chat_events_yields_text_and_assembled_tool_calls():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return sse_response([
            json.dumps({"choices": [{"delta": {"content": "我先"}}]}, ensure_ascii=False),
            json.dumps({"choices": [{"delta": {"content": "看看"}}]}, ensure_ascii=False),
            json.dumps({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": "{\"pa"}}]}}]}),
            json.dumps({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "th\": \"a.md\"}"}}]}}]}),
            json.dumps({"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "c2", "function": {"name": "list_files", "arguments": "{}"}}]}}]}),
        ])

    tools = [{"type": "function", "function": {"name": "read_file"}}]
    events = list(make(handler).chat_events("chat", [{"role": "user", "content": "q"}], tools))
    assert events == [
        ("text", "我先"),
        ("text", "看看"),
        ("tool_calls", [
            {"id": "c1", "name": "read_file", "arguments": "{\"path\": \"a.md\"}"},
            {"id": "c2", "name": "list_files", "arguments": "{}"},
        ]),
    ]
    assert seen["body"]["stream"] is True and seen["body"]["tools"] == tools


def test_chat_events_without_tools_omits_the_field_and_http_errors_raise():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return sse_response([json.dumps({"choices": [{"delta": {"content": "好"}}]})])

    assert list(make(handler).chat_events("chat", [], None, reasoning="off")) == [("text", "好")]
    assert "tools" not in seen["body"]
    assert seen["body"]["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in seen["body"]
    seen.clear()
    list(make(handler).chat_events("chat", [], None, reasoning="high"))
    assert seen["body"]["thinking"] == {"type": "enabled"} and seen["body"]["reasoning_effort"] == "high"
    with pytest.raises(LLMError, match="500"):
        list(make(lambda r: httpx.Response(500, text="boom")).chat_events("chat", [], None))


def test_chat_events_reports_usage_and_the_model_that_answered():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return sse_response([
            json.dumps({"model": "real-model", "choices": [{"delta": {"content": "好"}}]}),
            json.dumps({"model": "real-model", "choices": [{"delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 31, "completion_tokens": 58, "total_tokens": 89, "prompt_tokens_details": {}}}),
        ])

    events = list(make(handler).chat_events("configured", [], None))
    assert events == [("text", "好"), ("usage", {"model": "real-model", "prompt_tokens": 31, "completion_tokens": 58, "total_tokens": 89})]
    assert seen["body"]["stream_options"] == {"include_usage": True}


def test_chat_events_without_usage_from_the_server_yields_no_usage_event():
    events = list(make(lambda r: sse_response([json.dumps({"choices": [{"delta": {"content": "好"}}]})])).chat_events("m", [], None))
    assert events == [("text", "好")]

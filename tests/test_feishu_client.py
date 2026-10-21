import json

import httpx
import pytest

from sundocs.feishu.client import FeishuClient, FeishuError

TOKEN_PATH = "/open-apis/auth/v3/tenant_access_token/internal"


def ok(data=None):
    return httpx.Response(200, json={"code": 0, "msg": "success", "data": data or {}})


def make(handler, **kw):
    return FeishuClient("https://feishu.test", "app", "secret", transport=httpx.MockTransport(handler), **kw)


def test_authenticate_errors():
    def bad(request):
        return httpx.Response(200, json={"code": 10014, "msg": "app secret invalid"})

    with pytest.raises(FeishuError) as info:
        make(bad).authenticate()
    assert info.value.stage == "credentials" and info.value.code == 10014

    def down(request):
        raise httpx.ConnectError("no route")

    with pytest.raises(FeishuError) as info:
        make(down).authenticate()
    assert info.value.stage == "network"


def test_api_error_carries_code():
    def handler(request):
        if request.url.path == TOKEN_PATH:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "t"})
        assert request.headers["authorization"] == "Bearer t"
        return httpx.Response(200, json={"code": 131006, "msg": "permission denied"})

    with pytest.raises(FeishuError) as info:
        make(handler).get_node("root")
    assert info.value.stage == "api" and info.value.code == 131006


def token_counting_handler(business):
    hits = {"token": 0}

    def handler(request):
        if request.url.path == TOKEN_PATH:
            hits["token"] += 1
            return httpx.Response(200, json={"code": 0, "tenant_access_token": f"t{hits['token']}", "expire": 7200})
        return business(request)

    return handler, hits


def test_token_cached_across_calls():
    handler, hits = token_counting_handler(lambda request: ok({"node": {"space_id": "sp"}}))
    client = make(handler)
    client.get_node("a")
    client.get_node("b")
    assert hits["token"] == 1


def test_token_refreshed_after_expiry():
    now = [0.0]
    seen = []

    def business(request):
        seen.append(request.headers["authorization"])
        return ok({"node": {"space_id": "sp"}})

    handler, hits = token_counting_handler(business)
    client = make(handler, clock=lambda: now[0])
    client.get_node("a")
    now[0] = 7200 - 300
    client.get_node("b")
    assert hits["token"] == 2
    assert seen == ["Bearer t1", "Bearer t2"]


def test_token_invalid_code_reauthenticates_and_retries_once():
    responses = [
        httpx.Response(200, json={"code": 99991663, "msg": "invalid access token"}),
        ok({"node": {"space_id": "sp"}}),
    ]
    handler, hits = token_counting_handler(lambda request: responses.pop(0))
    assert make(handler).get_node("a") == {"space_id": "sp"}
    assert hits["token"] == 2


def test_token_invalid_twice_raises():
    handler, hits = token_counting_handler(
        lambda request: httpx.Response(200, json={"code": 99991663, "msg": "invalid access token"})
    )
    with pytest.raises(FeishuError) as info:
        make(handler).get_node("a")
    assert info.value.stage == "api" and info.value.code == 99991663
    assert hits["token"] == 2


def test_replace_document_clears_converts_and_inserts_in_chunks():
    calls = []

    def handler(request: httpx.Request):
        path = request.url.path
        if path == TOKEN_PATH:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "t"})
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, path, body))
        if request.method == "GET" and path == "/open-apis/docx/v1/documents/doc1/blocks/doc1":
            return ok({"block": {"block_id": "doc1", "children": ["x1", "x2"]}})
        if path.endswith("/children/batch_delete"):
            return ok()
        if path == "/open-apis/docx/v1/documents/blocks/convert":
            return ok({
                "first_level_block_ids": ["a", "b"],
                "blocks": [
                    {"block_id": "a", "block_type": 2, "children": []},
                    {"block_id": "b", "block_type": 31, "children": ["c"],
                     "table": {"property": {"row_size": 1, "merge_info": [{}]}}},
                    {"block_id": "c", "block_type": 32, "children": []},
                ],
            })
        if path.endswith("/descendant"):
            return ok()
        raise AssertionError(path)

    make(handler, max_blocks=2).replace_document("doc1", "# 标题\n")
    methods = [(m, p.rsplit("/", 1)[-1]) for m, p, _ in calls]
    assert methods == [
        ("POST", "convert"),
        ("GET", "doc1"),
        ("DELETE", "batch_delete"),
        ("POST", "descendant"),
        ("POST", "descendant"),
    ]
    assert calls[2][2] == {"start_index": 0, "end_index": 2}
    first, second = calls[3][2], calls[4][2]
    assert first["children_id"] == ["a"] and first["index"] == 0
    assert second["children_id"] == ["b"] and second["index"] == 1
    assert [b["block_id"] for b in second["descendants"]] == ["b", "c"]
    assert "merge_info" not in second["descendants"][0]["table"]["property"]


def test_replace_document_with_empty_markdown_only_clears():
    paths = []

    def handler(request):
        if request.url.path == TOKEN_PATH:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "t"})
        paths.append(request.url.path)
        return ok({"block": {"block_id": "d", "children": []}})

    make(handler).replace_document("d", "")
    assert paths == ["/open-apis/docx/v1/documents/d/blocks/d"]


def test_replace_document_keeps_content_when_convert_fails():
    paths = []

    def handler(request):
        if request.url.path == TOKEN_PATH:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "t"})
        paths.append(request.url.path)
        if request.url.path == "/open-apis/docx/v1/documents/blocks/convert":
            return httpx.Response(200, json={"code": 1770001, "msg": "invalid param"})
        return ok({"block": {"block_id": "d", "children": ["x1"]}})

    with pytest.raises(FeishuError) as info:
        make(handler).replace_document("d", "# 标题\n")
    assert info.value.code == 1770001
    assert not any(path.endswith("/batch_delete") for path in paths)

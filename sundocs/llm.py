from __future__ import annotations

import json
from typing import Any, Iterator

import httpx


class LLMError(RuntimeError):
    pass


def thinking_payload(level: str) -> dict[str, Any]:
    """DeepSeek 兼容的思考等级。off 关闭思考，其余打开并设置 reasoning_effort。"""
    if level == "off":
        return {"thinking": {"type": "disabled"}}
    return {"thinking": {"type": "enabled"}, "reasoning_effort": level}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _malformed(path: str, body: Any) -> LLMError:
    return LLMError(f"模型接口返回格式不符：{path} {json.dumps(body, ensure_ascii=False)[:200]}")


class LLMClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 120.0,
        embedding_blocks: bool = False,
    ):
        # 部分网关的嵌入接口要求 input 是 [{"type": "text", "text": ...}]，而不是字符串数组
        self._embedding_blocks = embedding_blocks
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._base = base_url.rstrip("/")
        self._http = httpx.Client(base_url=self._base + "/", headers=headers, timeout=timeout, transport=transport)

    def _unreachable(self, exc: Exception) -> LLMError:
        return LLMError(f"无法连接模型接口 {self._base}：{exc}")

    def _post(self, path: str, payload: dict[str, Any]) -> dict:
        try:
            resp = self._http.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc
        if resp.status_code >= 400:
            raise LLMError(f"模型接口 {path} 返回 {resp.status_code}：{resp.text[:300]}")
        try:
            return resp.json()
        except ValueError as exc:
            raise LLMError(f"模型接口 {path} 返回的不是 JSON：{resp.text[:200]}") from exc

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        inputs = [{"type": "text", "text": text} for text in texts] if self._embedding_blocks else list(texts)
        body = self._post("embeddings", {"model": model, "input": inputs})
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or not all(
            isinstance(item, dict) and _is_int(item.get("index", 0)) and isinstance(item.get("embedding"), list)
            for item in data
        ):
            raise _malformed("embeddings", body)
        items = sorted(data, key=lambda item: item.get("index", 0))
        if len(items) != len(texts):
            raise LLMError(f"嵌入接口返回 {len(items)} 条向量，期望 {len(texts)} 条")
        vectors = [item["embedding"] for item in items]
        if len({len(v) for v in vectors}) > 1 or not all(_is_number(x) for v in vectors for x in v):
            raise _malformed("embeddings", body)
        return vectors

    def rerank(self, model: str, query: str, documents: list[str]) -> list[int]:
        body = self._post("rerank", {"model": model, "query": query, "documents": list(documents)})
        results = (body.get("results") or []) if isinstance(body, dict) else None
        if not isinstance(results, list) or not all(
            isinstance(r, dict) and _is_int(r.get("index")) and _is_number(r.get("relevance_score", r.get("score", 0.0)))
            for r in results
        ):
            raise _malformed("rerank", body)
        ranked = sorted(results, key=lambda r: r.get("relevance_score", r.get("score", 0.0)), reverse=True)
        return [r["index"] for r in ranked if 0 <= r["index"] < len(documents)]

    def complete(self, model: str, messages: list[dict]) -> str:
        """一次性（非流式）对话补全，返回回复文本。"""
        body = self._post("chat/completions", {"model": model, "messages": messages, "stream": False})
        choices = body.get("choices") if isinstance(body, dict) else None
        message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise _malformed("chat/completions", body)
        return content

    def chat_events(
        self, model: str, messages: list[dict], tools: list[dict] | None = None, reasoning: str | None = None
    ) -> Iterator[tuple[str, Any]]:
        """流式对话，支持工具调用：依次产出 ("text", 片段)，流结束时若模型请求了工具再产出 ("tool_calls", [...])。"""
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
        if reasoning:
            payload.update(thinking_payload(reasoning))
        if tools:
            payload["tools"] = tools
        pending: dict[int, dict[str, str]] = {}
        usage: dict | None = None
        answered_by = model
        try:
            with self._http.stream("POST", "chat/completions", json=payload) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    raise LLMError(f"对话接口返回 {resp.status_code}：{resp.text[:300]}")
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if isinstance(chunk.get("model"), str) and chunk["model"]:
                        answered_by = chunk["model"]
                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield ("text", delta["content"])
                        for call in delta.get("tool_calls") or []:
                            slot = pending.setdefault(int(call.get("index", 0)), {"id": "", "name": "", "arguments": ""})
                            function = call.get("function") or {}
                            slot["id"] = call.get("id") or slot["id"]
                            slot["name"] = function.get("name") or slot["name"]
                            slot["arguments"] += function.get("arguments") or ""
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc
        if usage is not None:
            yield (
                "usage",
                {
                    "model": answered_by,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                },
            )
        if pending:
            yield ("tool_calls", [pending[index] for index in sorted(pending)])

    def chat_stream(self, model: str, messages: list[dict]) -> Iterator[str]:
        payload = {"model": model, "messages": messages, "stream": True}
        try:
            with self._http.stream("POST", "chat/completions", json=payload) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    raise LLMError(f"对话接口返回 {resp.status_code}：{resp.text[:300]}")
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    for choice in chunk.get("choices") or []:
                        content = (choice.get("delta") or {}).get("content")
                        if content:
                            yield content
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from exc

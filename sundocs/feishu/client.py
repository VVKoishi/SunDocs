from __future__ import annotations

import time
from typing import Any, Callable, Iterator

import httpx

TOKEN_INVALID_CODES = {99991661, 99991663, 99991668}


class FeishuError(RuntimeError):
    def __init__(self, stage: str, code: int | None, msg: str):
        super().__init__(f"code={code} {msg}" if code is not None else msg)
        self.stage = stage
        self.code = code
        self.msg = msg


def _chunks(first_level_ids: list[str], blocks: list[dict], limit: int) -> Iterator[tuple[list[str], list[dict]]]:
    by_id = {block["block_id"]: block for block in blocks}

    def subtree(block_id: str) -> list[dict]:
        out = [by_id[block_id]]
        for child in by_id[block_id].get("children") or []:
            out.extend(subtree(child))
        return out

    ids: list[str] = []
    part: list[dict] = []
    for block_id in first_level_ids:
        tree = subtree(block_id)
        if ids and len(part) + len(tree) > limit:
            yield ids, part
            ids, part = [], []
        ids.append(block_id)
        part.extend(tree)
    if ids:
        yield ids, part


class FeishuClient:
    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        transport: httpx.BaseTransport | None = None,
        max_blocks: int = 1000,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._http = httpx.Client(base_url=base_url, timeout=60.0, transport=transport)
        self._app_id = app_id
        self._app_secret = app_secret
        self._token: str | None = None
        self._expires_at = 0.0
        self._clock = clock
        self.max_blocks = max_blocks

    def authenticate(self) -> None:
        try:
            resp = self._http.post(
                "/open-apis/auth/v3/tenant_access_token/internal",
                json={"app_id": self._app_id, "app_secret": self._app_secret},
            )
            body = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise FeishuError("network", None, str(exc)) from exc
        if body.get("code") != 0:
            raise FeishuError("credentials", body.get("code"), body.get("msg", ""))
        self._token = body["tenant_access_token"]
        self._expires_at = self._clock() + body.get("expire", 7200) - 300

    def _call(self, method: str, url: str, **kwargs: Any) -> dict:
        body = self._request(method, url, **kwargs)
        if body.get("code") in TOKEN_INVALID_CODES:
            self._token = None
            body = self._request(method, url, **kwargs)
        if body.get("code") != 0:
            raise FeishuError("api", body.get("code"), body.get("msg", ""))
        return body.get("data") or {}

    def _request(self, method: str, url: str, **kwargs: Any) -> dict:
        if self._token is None or self._clock() >= self._expires_at:
            self.authenticate()
        try:
            resp = self._http.request(
                method, url, headers={"Authorization": f"Bearer {self._token}"}, **kwargs
            )
        except httpx.HTTPError as exc:
            raise FeishuError("network", None, str(exc)) from exc
        try:
            return resp.json()
        except ValueError as exc:
            raise FeishuError("api", resp.status_code, resp.text[:200]) from exc

    def get_node(self, token: str) -> dict:
        return self._call("GET", "/open-apis/wiki/v2/spaces/get_node", params={"token": token})["node"]

    def create_node(self, space_id: str, parent_token: str, title: str) -> dict:
        data = self._call(
            "POST",
            f"/open-apis/wiki/v2/spaces/{space_id}/nodes",
            json={"obj_type": "docx", "node_type": "origin", "parent_node_token": parent_token, "title": title},
        )
        return data["node"]

    def update_title(self, space_id: str, node_token: str, title: str) -> None:
        self._call(
            "POST", f"/open-apis/wiki/v2/spaces/{space_id}/nodes/{node_token}/update_title", json={"title": title}
        )

    def move_node(self, space_id: str, node_token: str, target_parent_token: str) -> None:
        self._call(
            "POST",
            f"/open-apis/wiki/v2/spaces/{space_id}/nodes/{node_token}/move",
            json={"target_parent_token": target_parent_token},
        )

    def replace_document(self, document_id: str, markdown: str) -> None:
        root_url = f"/open-apis/docx/v1/documents/{document_id}/blocks/{document_id}"
        converted = (
            self._call(
                "POST",
                "/open-apis/docx/v1/documents/blocks/convert",
                json={"content_type": "markdown", "content": markdown},
            )
            if markdown.strip()
            else {}
        )
        root = self._call("GET", root_url)["block"]
        count = len(root.get("children") or [])
        if count:
            self._call("DELETE", f"{root_url}/children/batch_delete", json={"start_index": 0, "end_index": count})
        blocks = converted.get("blocks") or []
        for block in blocks:
            table = block.get("table")
            if table and isinstance(table.get("property"), dict):
                table["property"].pop("merge_info", None)
        index = 0
        for ids, part in _chunks(converted.get("first_level_block_ids") or [], blocks, self.max_blocks):
            self._call("POST", f"{root_url}/descendant", json={"children_id": ids, "index": index, "descendants": part})
            index += len(ids)

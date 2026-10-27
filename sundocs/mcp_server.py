from __future__ import annotations

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from sundocs.knowledge import KnowledgeBase

SNIPPET_CHARS = 500


def _knowledge(store, root) -> KnowledgeBase | None:
    if not store.load().published_revision:
        return None
    return KnowledgeBase(root)


def read_doc(store, root, path: str, offset: int = 0) -> dict:
    """读取知识库目录里的任意文本文件（只读；目录以外的路径一律 not_found）。"""
    files = _knowledge(store, root)
    if files is None:
        return {"error": "not_found"}
    result = files.read_file(path, offset)
    return {"error": "not_found"} if "error" in result and "二进制" not in result["error"] else result


def list_docs(store, root, prefix: str = "", limit: int = 200) -> dict:
    files = _knowledge(store, root)
    return files.list_files(prefix, limit) if files else {"files": [], "total": 0, "truncated": False}


def search_docs(index, query: str, limit: int) -> dict:
    result = index.search(query, limit, per_document=2)
    payload: dict = {
        "mode": result.mode,
        "results": [
            {"title": hit.title, "path": hit.path, "heading": hit.heading, "snippet": hit.text[:SNIPPET_CHARS]}
            for hit in result.hits
        ],
    }
    if result.warning:
        payload["warning"] = result.warning
    return payload


def build_mcp(root, store, index) -> FastMCP:
    mcp = FastMCP(
        "sundocs",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @mcp.tool(description="在 SunDocs 文档中检索，返回相关片段、页面标题和带知识库前缀的路径（与站点 URL 对应）。")
    async def search(query: str, limit: int = 8) -> dict:
        return await anyio.to_thread.run_sync(search_docs, index, query, limit)

    @mcp.tool(description="列出知识库目录里的文件（只读）；prefix 是路径前缀（含知识库前缀，与列出的路径一致），省略则列出全部。")
    async def list_files(prefix: str = "", limit: int = 200) -> dict:
        return await anyio.to_thread.run_sync(list_docs, store, root, prefix, limit)

    @mcp.tool(description="按 list_files 返回的路径读取知识库里的文本文件（路径含知识库前缀，与站点 URL 去掉开头斜杠后一致）；长文件用 offset 分页。只读，目录以外的路径读不到。")
    async def read(path: str, offset: int = 0) -> dict:
        return await anyio.to_thread.run_sync(read_doc, store, root, path, offset)

    return mcp

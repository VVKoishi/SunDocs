from __future__ import annotations

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from sundocs.knowledge import KnowledgeBase

SNIPPET_CHARS = 500


def _knowledge(store, repo) -> KnowledgeBase | None:
    revision = store.load().published_revision
    return KnowledgeBase(repo, revision) if revision else None


def read_doc(store, repo, path: str, offset: int = 0) -> dict:
    """读取知识库目录里的任意文本文件（只读；目录以外的路径一律 not_found）。"""
    files = _knowledge(store, repo)
    if files is None:
        return {"error": "not_found"}
    result = files.read_file(path, offset)
    return {"error": "not_found"} if "error" in result and "二进制" not in result["error"] else result


def list_docs(store, repo, prefix: str = "", limit: int = 200) -> dict:
    files = _knowledge(store, repo)
    return files.list_files(prefix, limit) if files else {"files": [], "total": 0, "truncated": False}


def search_docs(index, query: str, limit: int) -> dict:
    result = index.search(query, limit)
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


def build_mcp(repo, store, index) -> FastMCP:
    mcp = FastMCP(
        "sundocs",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @mcp.tool(description="在 SunDocs 文档中检索，返回相关片段、页面标题、标题路径和仓库相对路径。")
    async def search(query: str, limit: int = 8) -> dict:
        return await anyio.to_thread.run_sync(search_docs, index, query, limit)

    @mcp.tool(description="列出知识库目录里的文件（只读）；prefix 是目录前缀，省略则列出全部。")
    async def list_files(prefix: str = "", limit: int = 200) -> dict:
        return await anyio.to_thread.run_sync(list_docs, store, repo, prefix, limit)

    @mcp.tool(description="按相对路径（例如 guides/start.mdx）读取知识库目录里的文本文件；长文件用 offset 分页。只读，目录以外的路径读不到。")
    async def read(path: str, offset: int = 0) -> dict:
        return await anyio.to_thread.run_sync(read_doc, store, repo, path, offset)

    return mcp

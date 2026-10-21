from __future__ import annotations

import contextlib
import json
import time
from dataclasses import asdict
from importlib import resources

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from sundocs.chat import MAX_REFS, SEARCH_LIMIT, site_url, answer_stream, build_suggest_messages, collect_hits, parse_suggestions, search_payload
from sundocs.docset import DocSet, extract_title
from sundocs.knowledge import KnowledgeBase
from sundocs.llm import LLMError
from sundocs.navigation import nav_menu
from sundocs.widget import static_dir

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


class NoCacheStaticFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _chat_page() -> str:
    return resources.files("sundocs").joinpath("static", "chat.html").read_text(encoding="utf-8")


def create_app(settings, repo, store, index, scheduler, mcp, chat_client=None, supervisor=None) -> Starlette:
    def published_docs() -> DocSet | None:
        revision = store.load().published_revision
        return DocSet.from_repo(repo, revision) if revision else None

    def load_source(site_path: str) -> str | None:
        docs = published_docs()
        path = docs.resolve_site_path(site_path) if docs else None
        if path is None:
            return None
        return repo.read_blob(docs.docs[path]).decode("utf-8", "replace")

    def markdown_response(text: str | None):
        if text is None:
            return PlainTextResponse("没有这份文档", status_code=404)
        return PlainTextResponse(text, media_type="text/markdown")

    def health_payload() -> dict:
        state = store.load()
        last = scheduler.last_result
        return {
            "branch": settings.branch,
            "branch_head": repo.rev_parse(settings.branch),
            "published_revision": state.published_revision,
            "synced_revision": state.synced_revision,
            "index": index.stats(),
            "index_mode": index.mode,
            "chat_configured": settings.chat_configured,
            "embedding_configured": settings.embedding_configured,
            "rerank_configured": settings.rerank_configured,
            "last_run": last.summary() if last else None,
            "next_retry_in_seconds": scheduler.next_retry_in(),
            "feishu": {
                "enabled": settings.feishu_enabled,
                "check": asdict(last.feishu_check) if last and last.feishu_check else None,
            },
            "processes": supervisor.status() if supervisor else {},
        }

    async def health(request: Request):
        return JSONResponse(await anyio.to_thread.run_sync(health_payload))

    async def source(request: Request):
        site_path = request.query_params.get("path", "/")
        return markdown_response(await anyio.to_thread.run_sync(load_source, site_path))

    async def raw(request: Request):
        path = request.path_params["path"]
        if not path.lower().endswith(".md"):
            return markdown_response(None)
        return markdown_response(await anyio.to_thread.run_sync(load_source, path[:-3]))

    async def sync(request: Request):
        host = request.client.host if request.client else ""
        if "x-forwarded-for" in request.headers or host not in LOCAL_HOSTS:
            return JSONResponse({"error": "只允许本机调用"}, status_code=403)
        scheduler.trigger()
        return JSONResponse({"queued": True}, status_code=202)

    async def search(request: Request):
        query = request.query_params.get("q", "")
        try:
            limit = int(request.query_params.get("limit", SEARCH_LIMIT))
        except ValueError:
            limit = SEARCH_LIMIT
        try:
            payload = await anyio.to_thread.run_sync(search_payload, index, query, limit)
        except Exception as exc:
            return JSONResponse({"error": f"搜索暂不可用：{exc}"}, status_code=503)
        return JSONResponse(payload)

    def load_nav() -> dict:
        try:
            data = json.loads((settings.publish_dir / "docs.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {"tabs": []}
        return {"tabs": nav_menu(data.get("navigation") if isinstance(data, dict) else None)}

    async def nav(request: Request):
        return JSONResponse(await anyio.to_thread.run_sync(load_nav), headers={"Cache-Control": "no-cache"})

    suggestion_cache: dict[tuple[str, str], list[str]] = {}

    def make_suggestions(site_path: str) -> dict:
        if chat_client is None or not settings.chat_configured:
            return {"suggestions": []}
        docs = published_docs()
        revision = store.load().published_revision or ""
        path = docs.resolve_site_path(site_path) if docs else None
        if docs is None or path is None:
            return {"suggestions": []}
        key = (revision, path)
        if key in suggestion_cache:
            return {"suggestions": suggestion_cache[key]}
        text = repo.read_blob(docs.docs[path]).decode("utf-8", "replace")
        try:
            raw = chat_client.complete(settings.llm_model, build_suggest_messages(extract_title(text, path), text))
        except LLMError as exc:
            return {"suggestions": [], "error": str(exc)}
        items = parse_suggestions(raw)
        if items:
            if len(suggestion_cache) >= 200:
                suggestion_cache.pop(next(iter(suggestion_cache)))
            suggestion_cache[key] = items
        return {"suggestions": items}

    async def suggest(request: Request):
        site_path = request.query_params.get("path", "")
        if not site_path:
            return JSONResponse({"suggestions": []})
        return JSONResponse(await anyio.to_thread.run_sync(make_suggestions, site_path), headers={"Cache-Control": "no-cache"})

    async def docs(request: Request):
        query = request.query_params.get("q", "")[:100]
        try:
            limit = int(request.query_params.get("limit", 50))
        except ValueError:
            limit = 50
        items = await anyio.to_thread.run_sync(index.list_documents, query, limit)
        return JSONResponse(
            {"docs": [{**item, "url": site_url(item["path"])} for item in items]}, headers={"Cache-Control": "no-cache"}
        )

    async def chat_page(request: Request):
        return HTMLResponse(_chat_page())

    async def chat_api(request: Request):
        started = time.monotonic()
        if chat_client is None or not settings.chat_configured:
            missing = [
                key
                for key, value in (
                    ("LLM_API_BASE", settings.llm_api_base),
                    ("LLM_API_KEY", settings.llm_api_key),
                    ("LLM_MODEL", settings.llm_model),
                )
                if not value
            ]
            detail = "、".join(missing) or "对话客户端"
            return JSONResponse({"error": f"问答未配置：sundocs.env 缺少 {detail}"}, status_code=503)
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "请求体不是 JSON"}, status_code=400)
        question = str(body.get("question") or "").strip()
        if not question:
            return JSONResponse({"error": "问题不能为空"}, status_code=400)
        history = body.get("history") if isinstance(body.get("history"), list) else []
        page = body.get("page") if isinstance(body.get("page"), str) else ""
        quote = body.get("quote") if isinstance(body.get("quote"), str) else None
        refs = [r for r in body["refs"] if isinstance(r, str)] if isinstance(body.get("refs"), list) else []

        def prepare():
            docs = published_docs() if page else None
            page_path = docs.resolve_site_path(page) if docs else None
            revision = store.load().published_revision
            files = KnowledgeBase(repo, revision) if revision else None  # 只读：只能列出、读取已发布知识库里的文件
            ref_docs = published_docs() if refs else None
            ref_paths = list(dict.fromkeys(p for p in (ref_docs.resolve_site_path(r) for r in refs[:20]) if p)) if ref_docs else []
            ref_paths = ref_paths[:MAX_REFS]
            titles = {d["path"]: d["title"] for d in index.list_documents(limit=200)} if ref_paths else {}
            ref_titles = [titles.get(p, p) for p in ref_paths]
            return (*collect_hits(index, question, page_path, ref_paths), files, ref_titles)

        hits, warning, files, ref_titles = await anyio.to_thread.run_sync(prepare)
        stream = answer_stream(
            chat_client, settings.llm_model, question, history, hits, warning, quote, files, started, ref_titles=ref_titles
        )
        return StreamingResponse(
            stream, media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    mcp_app = mcp.streamable_http_app()

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            yield

    return Starlette(
        routes=[
            Route("/sun/health", health),
            Route("/sun/source", source),
            Route("/sun/raw/{path:path}", raw),
            Route("/sun/sync", sync, methods=["POST"]),
            Route("/sun/search", search),
            Route("/sun/nav", nav),
            Route("/sun/suggest", suggest),
            Route("/sun/docs", docs),
            Route("/sun/chat", chat_page),
            Route("/sun/chat/api", chat_api, methods=["POST"]),
            Mount("/sun/static", app=NoCacheStaticFiles(directory=static_dir())),
            Mount("/", app=mcp_app),
        ],
        lifespan=lifespan,
    )

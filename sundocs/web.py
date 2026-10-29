from __future__ import annotations

import contextlib
import functools
import json
import time
from datetime import datetime
from dataclasses import asdict
from importlib import resources

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from sundocs.chat import MAX_REFS, SEARCH_LIMIT, site_url, answer_stream, build_suggest_messages, collect_hits, parse_suggestions, search_payload
from sundocs.docset import extract_title
from sundocs.filesource import published_docset, read_bytes
from sundocs.knowledge import KnowledgeBase
from sundocs.library import read_prefix_slug
from sundocs.scheduler import seconds_until_local_midnight
from sundocs.llm import LLMError
from sundocs.navigation import nav_menu
from sundocs.share import normalize_target
from sundocs.widget import static_dir

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
# sundocs sync 等这一次同步跑完的上限；超过就先返回「仍在进行」，同步在后台继续。
SYNC_WAIT_SECONDS = 120.0


class NoCacheStaticFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _chat_page() -> str:
    return resources.files("sundocs").joinpath("static", "chat.html").read_text(encoding="utf-8")


def create_app(settings, store, index, scheduler, mcp, chat_client=None, supervisor=None, links=None) -> Starlette:
    def published_docs():
        if not store.load().published_revision:
            return None
        return published_docset(settings.snapshot_dir, read_prefix_slug(settings.data_dir))

    def load_source(site_path: str) -> str | None:
        docs = published_docs()
        path = docs.resolve_site_path(site_path) if docs else None
        if path is None:
            return None
        data = read_bytes(settings.snapshot_dir, path)
        return data.decode("utf-8", "replace") if data is not None else None

    def markdown_response(text: str | None):
        if text is None:
            return PlainTextResponse("没有这份文档", status_code=404)
        return PlainTextResponse(text, media_type="text/markdown")

    def health_payload() -> dict:
        state = store.load()
        last = scheduler.last_result
        return {
            "document_dir": str(settings.repo_path),
            "sync_schedule": "local-midnight" if settings.poll_interval is None else "interval",
            "sync_interval_seconds": settings.poll_interval,
            "next_sync_in_seconds": (
                seconds_until_local_midnight(datetime.now().astimezone())
                if settings.poll_interval is None
                else settings.poll_interval
            ),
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
        ticket = scheduler.trigger()
        # 等这一次同步跑完再回结果，调用方（sundocs sync）就能直接列出改动；
        # 超过等待上限就先回「仍在进行」，同步在后台继续。
        result = await anyio.to_thread.run_sync(
            functools.partial(scheduler.wait_for_run, ticket, SYNC_WAIT_SECONDS)
        )
        if result is None:
            return JSONResponse({"pending": True}, status_code=202)
        return JSONResponse(result.summary())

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
        data = read_bytes(settings.snapshot_dir, path)
        text = data.decode("utf-8", "replace") if data is not None else ""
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

    async def share_create(request: Request):
        """页面上的分享按钮调用：把当前路径登记成短码，返回可复制的完整地址。"""
        payload = {}
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        path = normalize_target(str(payload.get("path") or ""))
        if path is None:
            return JSONResponse({"error": "分享地址无效"}, status_code=400)
        if links is None:
            return JSONResponse({"error": "分享暂不可用"}, status_code=503)
        base = str(request.base_url).rstrip("/")
        link = await anyio.to_thread.run_sync(links.create, path)
        return JSONResponse({"code": link.code, "url": f"{base}/s/{link.code}", "path": link.path})

    async def share_open(request: Request):
        """短码入口：查表后 302 回真实地址（中文路径、锚点都在里面）。"""
        code = request.path_params["code"]
        target = await anyio.to_thread.run_sync(links.resolve, code) if links is not None else None
        if target is None:
            return HTMLResponse(
                "<!doctype html><meta charset='utf-8'><title>链接不存在</title>"
                "<p style='font:16px/1.6 system-ui;padding:2rem'>这个分享链接不存在或已失效。</p>",
                status_code=404,
            )
        # 锚点由 /s/<code>#xxx 自带，浏览器跳转后会重新拼在当前地址后面
        return RedirectResponse(target, status_code=302)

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
            files = KnowledgeBase(settings.snapshot_dir) if revision else None  # 只读：只能列出、读取已发布的文档目录
            ref_docs = published_docs() if refs else None
            ref_paths = list(dict.fromkeys(p for p in (ref_docs.resolve_site_path(r) for r in refs[:20]) if p)) if ref_docs else []
            ref_paths = ref_paths[:MAX_REFS]
            titles = {d["path"]: d["title"] for d in index.list_documents(limit=200)} if ref_paths else {}
            ref_titles = [titles.get(p, p) for p in ref_paths]
            return (*collect_hits(index, question, page_path, ref_paths), files, ref_titles)

        hits, warning, files, ref_titles = await anyio.to_thread.run_sync(prepare)
        channel = body.get("channel") if isinstance(body.get("channel"), str) else ""
        reasoning = settings.llm_search_reasoning if channel == "search" else settings.llm_assistant_reasoning
        stream = answer_stream(
            chat_client,
            settings.llm_model,
            question,
            history,
            hits,
            warning,
            quote,
            files,
            started,
            ref_titles=ref_titles,
            reasoning=reasoning,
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
            Route("/sun/share", share_create, methods=["POST"]),
            Route("/s/{code}", share_open),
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

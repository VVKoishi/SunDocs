"""发布副本里的站内绝对链接补上知识库前缀。相对链接随目录一起移动，不用改。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

_FENCE = ("```", "~~~")
_LINK = re.compile(r"""(?P<open>\]\(|\bhref\s*=\s*["'])(?P<url>/[^"'()\s#?]*)(?P<tail>[#?][^"'()\s]*)?""")


def _stems(doc_paths: Iterable[str]) -> set[str]:
    return {path.rsplit(".", 1)[0] for path in doc_paths}


def _is_doc_url(url: str, stems: set[str]) -> bool:
    body = url[1:]
    lowered = body.lower()
    for suffix in (".mdx", ".md"):
        if lowered.endswith(suffix):
            body = body[: -len(suffix)]
            break
    if not body or body.endswith("/"):
        return False
    candidates = {body, body[: -len("/index")] if body.endswith("/index") else f"{body}/index"}
    return any(candidate in stems for candidate in candidates)


def _rewrite_line(line: str, slug: str, stems: set[str]) -> str:
    def replace(match: re.Match) -> str:
        url = match.group("url")
        if url.startswith("//") or url == f"/{slug}" or url.startswith(f"/{slug}/"):
            return match.group(0)
        if not _is_doc_url(url, stems):
            return match.group(0)
        tail = match.group("tail") or ""
        return f"{match.group('open')}/{slug}{url}{tail}"

    return _LINK.sub(replace, line)


def rewrite_text(text: str, slug: str, doc_paths: Iterable[str]) -> str:
    if not slug:
        return text
    stems = _stems(doc_paths)
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    fence: str | None = None
    for line in lines:
        stripped = line.lstrip()
        opener = next((mark for mark in _FENCE if stripped.startswith(mark)), None)
        if fence:
            if stripped.startswith(fence):
                fence = None
            out.append(line)
            continue
        if opener:
            fence = opener
            out.append(line)
            continue
        out.append(_rewrite_line(line, slug, stems))
    return "".join(out)


def rewrite_doc_links(content_root: Path, doc_paths: Iterable[str], slug: str) -> int:
    """给发布目录里指向本知识库页面的绝对链接加上前缀。只改发布副本。"""
    if not slug:
        return 0
    paths = list(doc_paths)
    changed = 0
    for rel in paths:
        path = Path(content_root) / rel
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        updated = rewrite_text(text, slug, paths)
        if updated == text:
            continue
        try:
            path.write_bytes(updated.encode("utf-8"))
        except OSError:
            continue
        changed += 1
    return changed

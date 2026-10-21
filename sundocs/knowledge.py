from __future__ import annotations

import re

from sundocs.docset import DOC_SUFFIXES, extract_title
from sundocs.gitrepo import GitError

MAX_READ_CHARS = 20000
MAX_LIST = 200

NOT_FOUND = "文件不存在，或不在知识库目录内（只能访问已提供目录里的文件）"
_DRIVE = re.compile(r"^[A-Za-z]:")


def normalize_path(raw: object) -> str | None:
    """把各种写法的相对路径规整成仓库内的 "a/b/c"；绝对路径、盘符、UNC、含 ".." 或空字节的一律拒绝（返回 None）。"""
    if not isinstance(raw, str) or "\0" in raw:
        return None
    text = raw.replace("\\", "/").strip()
    if _DRIVE.match(text) or text.startswith("//") or ":" in text:
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return None
    return "/".join(parts) if parts else ""


class KnowledgeBase:
    """知识库目录（某个提交里的全部已跟踪文件）的只读视图：只能列出和读取，没有任何写入能力。

    所有访问都是"在该提交的文件清单里按路径查找，再按 blob 读取"，不经过磁盘路径，所以路径穿越、
    读取目录外的文件、跟随符号链接都做不到；读不到就统一返回同一个错误，不透露目录外的任何信息。
    """

    def __init__(self, repo, revision: str):
        self._repo = repo
        self._tree = repo.list_tree(revision)

    @property
    def paths(self) -> frozenset[str]:
        return frozenset(self._tree)

    def list_files(self, prefix: str = "", limit: int = MAX_LIST) -> dict:
        base = normalize_path(prefix)
        if base is None:
            return {"files": [], "total": 0, "truncated": False}
        matches = sorted(
            (p for p in self._tree if not base or p == base or p.startswith(base + "/")),
            key=lambda p: (p.casefold(), p),
        )
        limit = max(1, min(int(limit), MAX_LIST)) if isinstance(limit, int) else MAX_LIST
        shown = matches[:limit]
        return {
            "files": [{"path": p, "type": "doc" if p.lower().endswith(DOC_SUFFIXES) else "file"} for p in shown],
            "total": len(matches),
            "truncated": len(matches) > len(shown),
        }

    def read_file(self, path: object, offset: int = 0) -> dict:
        normalized = normalize_path(path)
        sha = self._tree.get(normalized) if normalized else None
        if sha is None:
            return {"error": NOT_FOUND}
        try:
            data = self._repo.read_blob(sha)
        except GitError:
            return {"error": NOT_FOUND}
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return {"error": "这是二进制文件（如图片），只能列出，不能读取内容"}
        start = max(0, offset) if isinstance(offset, int) else 0
        chunk = text[start : start + MAX_READ_CHARS]
        end = start + len(chunk)
        result = {
            "path": normalized,
            "content": chunk,
            "total_chars": len(text),
            "next_offset": end if end < len(text) else None,
        }
        if normalized.lower().endswith(DOC_SUFFIXES):
            result["title"] = extract_title(text, normalized)
        return result

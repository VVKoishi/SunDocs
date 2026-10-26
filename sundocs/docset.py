from __future__ import annotations

import posixpath
import re
from typing import TYPE_CHECKING
from urllib.parse import unquote

import pathspec
import yaml

if TYPE_CHECKING:
    from sundocs.gitrepo import GitRepo

DOC_SUFFIXES = (".md", ".mdx")
ALWAYS_EXCLUDED = ["snippets/", "node_modules/"]
FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
FENCE = re.compile(r"^\s*(```|~~~)")


def normalize_text(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n")


def extract_title(text: str, path: str) -> str:
    match = FRONTMATTER.match(normalize_text(text))
    if match:
        try:
            data = yaml.safe_load(match.group(1))
        except yaml.YAMLError:
            data = None
        if isinstance(data, dict):
            title = data.get("title")
            if isinstance(title, str) and title.strip():
                return title.strip()
    return posixpath.basename(path).rsplit(".", 1)[0]


def _normalize_path(path: str) -> str | None:
    # 地址栏里的中文路径是百分号编码，浏览器再编码一次后这里才第一次还原成文件名。
    cleaned = unquote(path).replace("\\", "/").strip().strip("/")
    if "\0" in cleaned:
        return None
    if not cleaned:
        return ""
    normalized = posixpath.normpath(cleaned)
    if normalized.startswith("..") or ":" in normalized:
        return None
    return normalized


class DocSet:
    def __init__(self, tree: dict[str, str], mintignore: str = ""):
        spec = pathspec.GitIgnoreSpec.from_lines([*ALWAYS_EXCLUDED, *mintignore.splitlines()])
        self.docs = {
            path: sha
            for path, sha in tree.items()
            if path.lower().endswith(DOC_SUFFIXES) and not spec.match_file(path)
        }

    @classmethod
    def from_blobs(cls, tree: dict[str, str], read) -> DocSet:
        ignore_sha = tree.get(".mintignore")
        ignore = read(ignore_sha).decode("utf-8", "replace") if ignore_sha else ""
        return cls(tree, ignore)

    @classmethod
    def from_repo(cls, repo: GitRepo, rev: str) -> DocSet:
        return cls.from_blobs(repo.list_tree(rev), repo.read_blob)

    def prefixed(self, prefix: str) -> DocSet:
        """路径前面加上知识库前缀。不再按 mintignore 过滤，调用前应已经滤好。"""
        if not prefix:
            return self
        clone = DocSet.__new__(DocSet)
        clone.docs = {f"{prefix}/{path}": sha for path, sha in self.docs.items()}
        return clone

    def get(self, path: str) -> str | None:
        normalized = _normalize_path(path)
        return self.docs.get(normalized) if normalized else None

    def resolve_site_path(self, site_path: str) -> str | None:
        base = _normalize_path(site_path.split("?", 1)[0])
        if base is None:
            return None
        if base == "":
            candidates = ["index.mdx", "index.md"]
        else:
            candidates = [f"{base}.mdx", f"{base}.md", f"{base}/index.mdx", f"{base}/index.md"]
            if base.lower().endswith(DOC_SUFFIXES):
                candidates.insert(0, base)
        for candidate in candidates:
            if candidate in self.docs:
                return candidate
        return None

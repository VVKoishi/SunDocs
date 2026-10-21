from __future__ import annotations

import posixpath
import re
from typing import TYPE_CHECKING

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
    cleaned = path.replace("\\", "/").strip().strip("/")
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
    def from_repo(cls, repo: GitRepo, rev: str) -> DocSet:
        tree = repo.list_tree(rev)
        ignore_sha = tree.get(".mintignore")
        ignore = repo.read_blob(ignore_sha).decode("utf-8", "replace") if ignore_sha else ""
        return cls(tree, ignore)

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

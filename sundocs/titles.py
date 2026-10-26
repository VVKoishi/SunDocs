from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Iterable

import yaml

from sundocs.docset import DOC_SUFFIXES

log = logging.getLogger("sundocs.titles")

_FRONTMATTER = re.compile(r"\A(?P<bom>\ufeff?)---[ \t]*(?P<nl>\r?\n)(?P<body>.*?)(?:\r?\n)---[ \t]*(?:\r?\n|\Z)", re.S)
_ATX_HEADING = re.compile(r"^#{1,6}[ \t]+(?P<text>.+?)[ \t]*#*[ \t]*$")


def _stem(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    lowered = name.lower()
    for suffix in DOC_SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _has_title(body: str) -> bool | None:
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError:
        return None
    if not isinstance(data, dict):
        return False
    return any(isinstance(data.get(key), str) and data[key].strip() for key in ("title", "sidebarTitle"))


def _with_title(text: str, stem: str) -> str | None:
    """返回补上标题后的全文；已有标题或前言无法解析时返回 None。"""
    title = f"title: {json.dumps(stem, ensure_ascii=False)}"
    match = _FRONTMATTER.match(text)
    if match is None:
        newline = "\r\n" if "\r\n" in text else "\n"
        bom = "\ufeff" if text.startswith("\ufeff") else ""
        return f"{bom}---{newline}{title}{newline}---{newline}{newline}{text.removeprefix(bom)}"
    has_title = _has_title(match.group("body"))
    if has_title is None or has_title:
        return None
    insert_at = match.start("body")
    return f"{text[:insert_at]}{title}{match.group('nl')}{text[insert_at:]}"


def _without_duplicate_heading(text: str, stem: str) -> str | None:
    """正文第一行标题和文件名相同时，返回去掉这一行后的全文；否则返回 None。"""
    match = _FRONTMATTER.match(text)
    body_at = match.end() if match else (1 if text.startswith("\ufeff") else 0)
    body = text[body_at:]
    lines = body.splitlines(keepends=True)
    index = 0
    while index < len(lines) and lines[index].strip() == "":
        index += 1
    if index >= len(lines):
        return None
    heading = _ATX_HEADING.fullmatch(lines[index].rstrip("\r\n"))
    if heading is None or heading.group("text").strip() != stem:
        return None
    del lines[index]
    if index < len(lines) and lines[index].strip() == "":
        del lines[index]
    return text[:body_at] + "".join(lines)


def hide_duplicate_headings(publish_dir: Path, doc_paths: Iterable[str]) -> int:
    """文件名和正文第一行标题一样时，从发布副本里去掉这一行。

    页头已经显示文件名，正文里再留一句相同的标题会在页面上叠成两行。只改发布目录。
    """
    changed = 0
    for rel in doc_paths:
        path = Path(publish_dir) / rel
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        updated = _without_duplicate_heading(text, _stem(rel))
        if updated is None or updated == text:
            continue
        try:
            path.write_bytes(updated.encode("utf-8"))
        except OSError as exc:
            log.warning("无法去掉 %s 的重复标题：%s", rel, exc)
            continue
        changed += 1
    return changed


def ensure_titles(publish_dir: Path, doc_paths: Iterable[str]) -> int:
    """给没有 title 的页面补上以文件名（去掉 .md / .mdx）为内容的标题。

    Mintlify 对没有标题的页面会把文件名美化成 "2026 10 13 widget item ..." 之类（连字符变空格），
    这里直接写入原始文件名，导航里就不会被改写。只改发布目录里的副本，文档仓库不受影响。
    """
    changed = 0
    for rel in doc_paths:
        path = Path(publish_dir) / rel
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        updated = _with_title(text, _stem(rel))
        if updated is None:
            continue
        try:
            path.write_bytes(updated.encode("utf-8"))
        except OSError as exc:
            log.warning("无法给 %s 补标题：%s", rel, exc)
            continue
        changed += 1
    return changed

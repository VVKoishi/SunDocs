from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

from sundocs.docset import DOC_SUFFIXES

log = logging.getLogger("sundocs.navigation")


class _Node:
    def __init__(self) -> None:
        self.pages: set[str] = set()
        self.dirs: dict[str, _Node] = {}


def _stem(name: str) -> str | None:
    lowered = name.lower()
    for suffix in DOC_SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return None


def _normalize_dir(raw: str) -> list[str] | None:
    """返回目录的各级名称；空串或 "." 表示文档仓库根目录（返回空列表）；非法返回 None。"""
    cleaned = raw.replace("\\", "/").strip().strip("/")
    if cleaned in ("", "."):
        return [] if raw.strip() else None
    parts = cleaned.split("/")
    if any(part in ("", ".", "..") or ":" in part for part in parts):
        return None
    return parts


def _subtree(doc_paths: Iterable[str], parts: list[str]) -> _Node | None:
    root = _Node()
    found = False
    for path in doc_paths:
        segments = path.split("/")
        if segments[: len(parts)] != parts or len(segments) <= len(parts):
            continue
        stem = _stem(segments[-1])
        if stem is None:
            continue
        node = root
        for folder in segments[len(parts) : -1]:
            node = node.dirs.setdefault(folder, _Node())
        node.pages.add(stem)
        found = True
    return root if found else None


def _join(prefix: str, name: str) -> str:
    return f"{prefix}/{name}" if prefix else name


def _item_key(name: str, is_page: bool) -> tuple:
    if is_page and name.casefold() == "index":
        return (0, "", name, 0)
    return (1, name.casefold(), name, 0 if is_page else 1)


def _group_entries(prefix: str, label: str, node: _Node) -> list[tuple[str, dict]]:
    """一个文件夹对应的分组。文件夹里没有页面、只有子文件夹时折叠：直接展示子文件夹，名称写成 父/子。"""
    if node.pages or not node.dirs:
        return [(label, {"group": label, "pages": _items(prefix, node)})]
    entries: list[tuple[str, dict]] = []
    for name, child in node.dirs.items():
        entries.extend(_group_entries(_join(prefix, name), f"{label}/{name}", child))
    return entries


def _items(prefix: str, node: _Node) -> list:
    entries = [(_item_key(name, True), _join(prefix, name)) for name in node.pages]
    for name, child in node.dirs.items():
        for label, group in _group_entries(_join(prefix, name), name, child):
            entries.append((_item_key(label, False), group))
    return [item for _, item in sorted(entries, key=lambda entry: entry[0])]


def _parse_tab(raw: object) -> tuple[list[str], str | None] | str:
    """解析 sundocs.tabs 的一项：字符串路径，或 {"path": ..., "name": 显示别名}。出错返回错误说明。"""
    if isinstance(raw, str):
        path, alias = raw, None
    elif isinstance(raw, dict) and isinstance(raw.get("path"), str) and isinstance(raw.get("name", ""), str):
        path, alias = raw["path"], raw.get("name") or None
    else:
        return f"大导航配置项必须是路径字符串，或带 path（可选 name）的对象：{raw!r}"
    parts = _normalize_dir(path)
    if parts is None:
        return f"大导航路径非法：{path}"
    return parts, alias


def _prefix_tree(items: list, prefix: str) -> list:
    """页面路径加上知识库前缀；分组名称保持原样。"""
    if not prefix:
        return items
    prefixed = []
    for item in items:
        if isinstance(item, str):
            prefixed.append(f"{prefix}/{item}" if item else prefix)
        else:
            prefixed.append({**item, "pages": _prefix_tree(item["pages"], prefix)})
    return prefixed


def build_tabs(
    doc_paths: Iterable[str],
    tabs_config: Iterable[object],
    root_name: str = "docs",
    path_prefix: str = "",
) -> tuple[list[dict], list[str]]:
    paths = list(doc_paths)
    tabs: list[dict] = []
    warnings: list[str] = []
    for raw in tabs_config:
        parsed = _parse_tab(raw)
        if isinstance(parsed, str):
            warnings.append(parsed)
            continue
        parts, alias = parsed
        label = raw if isinstance(raw, str) else raw["path"]
        root = _subtree(paths, parts)
        if root is None:
            warnings.append(f"大导航文件夹不存在或没有页面：{label}")
            continue
        name = alias or (parts[-1] if parts else root_name)
        # 页面和文件夹放在同一个 pages 里：文件夹成为可折叠的分组，直接放在标签页文件夹里的页面不再套一层同名分组
        pages = _prefix_tree(_items("/".join(parts), root), path_prefix)
        tabs.append({"tab": name, "pages": pages})
    return tabs, warnings


def _first_page(items: list) -> str | None:
    for item in items:
        if isinstance(item, str):
            return item
        found = _first_page(item["pages"])
        if found:
            return found
    return None


def _all_pages(items: list) -> list[str]:
    pages: list[str] = []
    for item in items:
        pages.extend([item] if isinstance(item, str) else _all_pages(item["pages"]))
    return pages


def _page_href(page: str) -> str:
    segments = page.split("/")
    if segments[-1] == "index":
        segments = segments[:-1]
    return quote("/" + "/".join(segments), safe="/")


def nav_menu(navigation: object) -> list[dict]:
    """给顶部标签页的悬浮目录用：每个有两个及以上文件夹的标签页，列出这些文件夹、第一篇文档的链接和页面数。"""
    tabs = navigation.get("tabs") if isinstance(navigation, dict) else None
    if not isinstance(tabs, list):
        return []
    menu: list[dict] = []
    for tab in tabs:
        pages = tab.get("pages") if isinstance(tab, dict) else None
        groups = [item for item in pages if isinstance(item, dict)] if isinstance(pages, list) else []
        if len(groups) < 2:
            continue
        items = []
        for group in groups:
            first = _first_page(group["pages"])
            if first is None:
                continue
            all_pages = _all_pages(group["pages"])
            items.append(
                {
                    "name": group["group"],
                    "description": f"{len(all_pages)} 个页面",
                    "href": _page_href(first),
                    "pages": sorted(all_pages, key=lambda page: page.casefold()),
                }
            )
        if len(items) >= 2:
            menu.append({"tab": tab["tab"], "items": items})
    return menu


def _read_config(value: object) -> list | None:
    if not isinstance(value, dict):
        return None
    tabs = value.get("tabs")
    if not isinstance(tabs, list) or not tabs:
        return None
    return tabs


def apply_navigation(
    publish_dir: Path, doc_paths: Iterable[str], root_name: str = "docs", path_prefix: str = ""
) -> list[str]:
    """按 docs.json 的 sundocs.tabs 改写发布目录里的 navigation；任何问题都只记警告，不抛异常。"""
    target = Path(publish_dir) / "docs.json"
    warnings: list[str] = []
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        warnings.append(f"无法读取发布目录的 docs.json，跳过生成导航：{exc}")
    else:
        if not isinstance(data, dict):
            warnings.append("docs.json 顶层不是对象，跳过生成导航")
        elif "sundocs" in data:
            warnings.extend(_rewrite(target, data, doc_paths, root_name, path_prefix))
    for warning in warnings:
        log.warning(warning)
    return warnings


def _rewrite(target: Path, data: dict, doc_paths: Iterable[str], root_name: str, path_prefix: str = "") -> list[str]:
    warnings: list[str] = []
    tabs_config = _read_config(data.pop("sundocs"))
    if tabs_config is None:
        warnings.append("docs.json 的 sundocs.tabs 必须是非空列表，已忽略并保留原 navigation")
    else:
        tabs, warnings = build_tabs(doc_paths, tabs_config, root_name, path_prefix)
        if tabs:
            data["navigation"] = {"tabs": tabs}
        else:
            warnings.append("没有可用的大导航文件夹，已保留原 navigation")
    try:
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        warnings.append(f"写入发布目录的 docs.json 失败：{exc}")
    return warnings

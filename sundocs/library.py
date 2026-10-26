"""知识库路径前缀：用文档目录文件夹的原名。

文件夹名同时作为站点 URL 前缀和飞书父节点标题。导航上的显示别名不参与路径。
"""

from __future__ import annotations

import re
from pathlib import Path

LIBRARY_PREFIX_FILE = "library-prefix"
_UNSAFE_SLUG = re.compile(r'[\0<>:"|?*]')


def path_slug(name: str) -> str:
    """路径段：空白换成下划线。无法使用时返回空串。"""
    slug = re.sub(r"\s+", "_", name.strip())
    slug = slug.replace("/", "_").replace("\\", "_")
    if not slug or slug in {".", ".."} or _UNSAFE_SLUG.search(slug):
        return ""
    return slug


def library_names(root: Path, folder_name: str) -> tuple[str, str]:
    """返回 (飞书节点标题, URL 前缀)，都来自文档目录文件夹名。root 只为调用处签名保留。"""
    del root
    name = folder_name.strip() or "docs"
    return name, path_slug(name) or "docs"


def read_prefix_slug(data_dir: Path) -> str:
    try:
        return (Path(data_dir) / LIBRARY_PREFIX_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_prefix_slug(data_dir: Path, slug: str) -> None:
    path = Path(data_dir) / LIBRARY_PREFIX_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text(encoding="utf-8") == slug:
        return
    path.write_text(slug, encoding="utf-8")

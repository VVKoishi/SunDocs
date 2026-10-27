from __future__ import annotations

from pathlib import Path
from typing import Iterable

from sundocs.branding import apply_branding
from sundocs.links import rewrite_doc_links
from sundocs.navigation import apply_navigation
from sundocs.titles import ensure_titles, hide_duplicate_headings
from sundocs.widget import FAVICON_NAME, LOADER_NAME, STYLE_NAME, install_assets, install_loader

# 这些文件留在发布目录根上：Mintlify 读根上的 docs.json，并自动加载根上的脚本和样式。
ROOT_FILES = ("docs.json", LOADER_NAME, STYLE_NAME, FAVICON_NAME)


def prepare_publish(publish_dir: Path, doc_paths: Iterable[str], root_name: str, path_prefix: str = "") -> None:
    """把检出到发布目录的文档整理成 SunDocs 站点：注入脚本和样式、补页面标题、生成导航、统一站点品牌。

    每一步都可重复执行；只改发布目录里的副本，不动文档仓库。root_name 是文档仓库文件夹的名称，
    用作 "." 大导航的默认标题。path_prefix 是知识库别名对应的 URL 前缀，页面文件已经放在这个子目录里。
    """
    publish_dir = Path(publish_dir)
    paths = list(doc_paths)
    content = publish_dir / path_prefix if path_prefix else publish_dir
    install_loader(publish_dir)
    install_assets(publish_dir)
    ensure_titles(content, paths)
    hide_duplicate_headings(content, paths)
    rewrite_doc_links(content, paths, path_prefix)
    apply_navigation(publish_dir, paths, root_name, path_prefix)
    apply_branding(publish_dir)
    stale_map = publish_dir / "sun-urls.js"
    if stale_map.is_file():
        stale_map.unlink()

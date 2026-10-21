from __future__ import annotations

from pathlib import Path
from typing import Iterable

from sundocs.branding import apply_branding
from sundocs.navigation import apply_navigation
from sundocs.titles import ensure_titles
from sundocs.widget import install_assets, install_loader


def prepare_publish(publish_dir: Path, doc_paths: Iterable[str], root_name: str) -> None:
    """把检出到发布目录的文档整理成 SunDocs 站点：注入脚本和样式、补页面标题、生成导航、统一站点品牌。

    每一步都可重复执行；只改发布目录里的副本，不动文档仓库。root_name 是文档仓库文件夹的名称，
    用作 "." 大导航的默认标题。
    """
    paths = list(doc_paths)
    install_loader(publish_dir)
    install_assets(publish_dir)
    ensure_titles(publish_dir, paths)
    apply_navigation(publish_dir, paths, root_name)
    apply_branding(publish_dir)

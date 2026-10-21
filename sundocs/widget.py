from __future__ import annotations

from importlib import resources
from pathlib import Path

LOADER_NAME = "sun-loader.js"
STYLE_NAME = "sun-style.css"
FAVICON_NAME = "sun-favicon.svg"


def static_dir() -> Path:
    return Path(str(resources.files("sundocs").joinpath("static")))


def _install(publish_dir: Path, *names: str) -> None:
    if not publish_dir.is_dir():
        return
    for name in names:
        data = (static_dir() / name).read_bytes()
        target = publish_dir / name
        if not target.exists() or target.read_bytes() != data:  # 内容没变就不写，避免触发 mint 重新构建
            target.write_bytes(data)


def install_loader(publish_dir: Path) -> None:
    _install(publish_dir, LOADER_NAME)


def install_assets(publish_dir: Path) -> None:
    """Mintlify 会自动加载内容目录里的 .js / .css；标签页图标由 docs.json 的 favicon 指向。"""
    _install(publish_dir, STYLE_NAME, FAVICON_NAME)

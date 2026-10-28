"""SunDocs：把文档目录发布成局域网文档站，并带上检索与问答。"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sundocs")
except PackageNotFoundError:  # 源码目录里直接运行、没有装成包
    __version__ = "0.1.0"

__all__ = ["__version__"]

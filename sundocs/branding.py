from __future__ import annotations

import json
import logging
from pathlib import Path

from sundocs.widget import FAVICON_NAME

SITE_NAME = "SunDocs"

log = logging.getLogger("sundocs.branding")


def apply_branding(publish_dir: Path) -> list[str]:
    """站点名称固定为 SunDocs，标签页图标用 Mintlify 的 logo；文档仓库里写的 name / logo / favicon 不生效。

    站点标识属于 SunDocs，而不是被接入的某个文档仓库；页面左上角没有 logo 时 Mintlify 只显示 name 文本。
    """
    target = Path(publish_dir) / "docs.json"
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []  # 读不到或不是 JSON：导航那一步已经记过警告
    if not isinstance(data, dict):
        return []
    updated = {**data, "name": SITE_NAME, "favicon": f"/{FAVICON_NAME}"}
    updated.pop("logo", None)
    raw = target.read_bytes()
    text = json.dumps(updated, ensure_ascii=False, indent=2)
    if updated == data and not raw.startswith(b"\xef\xbb\xbf"):
        return []
    try:
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        warning = f"写入发布目录的 docs.json 失败（站点品牌）：{exc}"
        log.warning(warning)
        return [warning]
    return []

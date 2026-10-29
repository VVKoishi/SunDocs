"""分享短链：把带中文的长地址存成一个短码，别人访问短码时跳回真实地址。

短码只做跳转，不改地址栏里的原地址，也不影响站内路由。
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    code TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    created REAL NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0
);
"""

# 去掉容易看混的 0/O/1/l/I，短码要能照着念、照着敲。
ALPHABET = "23456789abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 7


@dataclass(frozen=True)
class Link:
    code: str
    path: str
    created: float
    hits: int


def normalize_target(raw: str) -> str | None:
    """只接受本站路径。绝对地址取其路径部分；结果必须以 / 开头且不含协议、换行和 .. 。"""
    value = (raw or "").strip()
    if not value:
        return None
    if "://" in value:
        parts = urlsplit(value)
        value = parts.path + (f"?{parts.query}" if parts.query else "")
    if not value.startswith("/"):
        value = "/" + value
    if "\n" in value or "\r" in value or ".." in value:
        return None
    # //host 会被当成协议相对地址，跳出去不安全
    if value.startswith("//"):
        return None
    return value


class LinkStore:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.executescript(SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        self._conn.close()

    def _new_code(self) -> str:
        while True:
            code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
            row = self._conn.execute("SELECT 1 FROM links WHERE code = ?", (code,)).fetchone()
            if row is None:
                return code

    def create(self, path: str) -> Link:
        """同一个地址复用已有短码，避免同一个页面越分享越多短码。"""
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT code, path, created, hits FROM links WHERE path = ? ORDER BY created LIMIT 1", (path,)
            ).fetchone()
            if row is not None:
                return Link(*row)
            code = self._new_code()
            created = time.time()
            self._conn.execute(
                "INSERT INTO links(code, path, created) VALUES (?, ?, ?)", (code, path, created)
            )
            return Link(code, path, created, 0)

    def resolve(self, code: str) -> str | None:
        if not code or len(code) > 64:
            return None
        with self._lock:
            row = self._conn.execute("SELECT path FROM links WHERE code = ?", (code,)).fetchone()
            if row is None:
                return None
            with self._conn:
                self._conn.execute("UPDATE links SET hits = hits + 1 WHERE code = ?", (code,))
            return row[0]

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM links").fetchone()[0])

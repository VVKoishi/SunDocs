from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from sundocs.config import Settings
from sundocs.docset import DOC_SUFFIXES, DocSet
from sundocs.feishu.check import FeishuCheck, self_check
from sundocs.feishu.sync import FeishuReport, sync_feishu
from sundocs.filesource import FileSource, Snapshot
from sundocs.index import Index, IndexReport
from sundocs.library import library_names, read_prefix_slug, write_prefix_slug
from sundocs.state import StateStore
from sundocs.publish import ROOT_FILES, prepare_publish

log = logging.getLogger("sundocs.engine")

_SKIP_DIRS = {".git", "node_modules", ".mintlify"}


def _page_files(root: Path) -> frozenset[str]:
    found = set()
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for name in files:
            if name.lower().endswith(DOC_SUFFIXES):
                found.add((Path(base) / name).relative_to(root).as_posix())
    return frozenset(found)


@dataclass
class RunResult:
    revision: str | None = None
    error: str | None = None
    index: IndexReport | None = None
    feishu_check: FeishuCheck | None = None
    feishu: FeishuReport | None = None

    @property
    def ok(self) -> bool:
        return (
            self.error is None
            and (self.index is None or self.index.ok)
            and (self.feishu_check is None or self.feishu_check.ok)
            and (self.feishu is None or self.feishu.ok)
        )

    def summary(self) -> dict:
        return {
            "ok": self.ok,
            "revision": self.revision,
            "error": self.error,
            "index": asdict(self.index) if self.index else None,
            "feishu_check": asdict(self.feishu_check) if self.feishu_check else None,
            "feishu": asdict(self.feishu) if self.feishu else None,
        }


class Engine:
    def __init__(self, settings: Settings, source: FileSource, store: StateStore, index: Index, feishu_client=None):
        self._settings = settings
        self._source = source
        self._store = store
        self._index = index
        self._feishu = feishu_client
        # 发布目录里文档页面被新增/删除/重命名后调用（mint 在 Windows 上热更新这类变化会写出反斜杠路径，需要重启）
        self.on_structure_change: Callable[[], None] | None = None

    def head(self) -> str | None:
        snap = self._source.scan()
        return None if snap is None else snap.revision

    def prepare_for_serve(self) -> bool:
        """启动前把文档目录同步到发布目录，并整理站点文件。目录不存在时返回 False。"""
        snap = self._source.scan()
        if snap is None:
            return False
        self._publish(snap, prepare=True)
        return True

    def _publish(self, snap: Snapshot, prepare: bool) -> None:
        s = self._settings
        state = self._store.load()
        _, slug = library_names(snap.root, s.repo_path.name)
        recorded = s.snapshot_rev_file.read_text(encoding="utf-8").strip() if s.snapshot_rev_file.is_file() else ""
        # 内容没变但还是旧的无前缀布局时也要重发，否则升级后 sundocs sync 不会挪文件。
        stale = (
            state.published_revision != snap.revision
            or recorded != snap.revision
            or not s.publish_dir.is_dir()
            or not s.snapshot_dir.is_dir()
            or read_prefix_slug(s.data_dir) != slug
        )
        before = _page_files(s.publish_dir) if stale and s.publish_dir.is_dir() else None
        source_docs = DocSet.from_blobs(snap.files, snap.read)
        if stale:
            snap.sync_into(s.snapshot_dir, prefix=slug)
            snap.sync_into(s.publish_dir, prefix=slug, hoist=ROOT_FILES)
        if stale or prepare:
            prepare_publish(s.publish_dir, source_docs.docs, s.repo_path.name, slug)
        if stale and before is not None and before != _page_files(s.publish_dir) and self.on_structure_change:
            try:
                self.on_structure_change()
            except Exception:
                log.exception("重启文档站进程失败")
        if stale:
            write_prefix_slug(s.data_dir, slug)
            s.snapshot_rev_file.write_text(snap.revision, encoding="utf-8")
            state.published_revision = snap.revision
            self._store.save(state)
            log.info("文档站已更新到 %s", snap.revision[:10])

    def run(self) -> RunResult:
        s = self._settings
        snap = self._source.scan()
        if snap is None:
            return RunResult(error=f"文档目录不存在：{s.repo_path}")

        state = self._store.load()

        def save() -> None:
            self._store.save(state)

        alias, slug = library_names(snap.root, s.repo_path.name)
        self._publish(snap, prepare=False)
        state = self._store.load()
        docs = DocSet.from_blobs(snap.files, snap.read)
        result = RunResult(revision=snap.revision)
        result.index = self._index.sync(docs.prefixed(slug), snap.read)
        if result.index.ok:
            state.synced_revision = snap.revision
            save()

        if self._feishu is not None:
            result.feishu_check = self_check(self._feishu, s.feishu_root_node_token)
            if result.feishu_check.ok:
                result.feishu = sync_feishu(
                    self._feishu, state, docs, snap.read, save,
                    result.feishu_check.space_id, s.feishu_root_node_token, alias,
                )
        return result

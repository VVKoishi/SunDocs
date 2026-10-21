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
from sundocs.gitrepo import GitRepo
from sundocs.index import Index, IndexReport
from sundocs.state import StateStore
from sundocs.publish import prepare_publish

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
    def __init__(self, settings: Settings, repo: GitRepo, store: StateStore, index: Index, feishu_client=None):
        self._settings = settings
        self._repo = repo
        self._store = store
        self._index = index
        self._feishu = feishu_client
        # 发布目录里文档页面被新增/删除/重命名后调用（mint 在 Windows 上热更新这类变化会写出反斜杠路径，需要重启）
        self.on_structure_change: Callable[[], None] | None = None

    def head(self) -> str | None:
        return self._repo.rev_parse(self._settings.branch)

    def run(self) -> RunResult:
        s = self._settings
        target = self.head()
        if target is None:
            return RunResult(error=f"文档仓库 {s.repo_path} 中找不到分支 {s.branch}")

        state = self._store.load()

        def save() -> None:
            self._store.save(state)

        docs = DocSet.from_repo(self._repo, target)
        if state.published_revision != target or not (s.publish_dir / ".git").exists():
            before = _page_files(s.publish_dir) if (s.publish_dir / ".git").exists() else None
            self._repo.checkout_worktree(s.publish_dir, target)
            prepare_publish(s.publish_dir, docs.docs, s.repo_path.name)
            if before is not None and before != _page_files(s.publish_dir) and self.on_structure_change:
                try:
                    self.on_structure_change()
                except Exception:
                    log.exception("重启文档站进程失败")
            state.published_revision = target
            save()
            log.info("文档站已切换到 %s", target[:10])

        result = RunResult(revision=target)

        result.index = self._index.sync(docs, self._repo.read_blob)
        if result.index.ok:
            state.synced_revision = target
            save()

        if self._feishu is not None:
            result.feishu_check = self_check(self._feishu, s.feishu_root_node_token)
            if result.feishu_check.ok:
                result.feishu = sync_feishu(
                    self._feishu, state, docs, self._repo.read_blob, save,
                    result.feishu_check.space_id, s.feishu_root_node_token,
                )
        return result

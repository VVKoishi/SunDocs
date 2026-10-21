from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


class GitRepo:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _run(self, *args: str, cwd: Path | None = None) -> bytes:
        # CREATE_NO_WINDOW：后台进程没有控制台，否则每条 git 命令都会弹出一个控制台窗口
        proc = subprocess.run(
            ["git", "-C", str(cwd or self.path), *args],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise GitError(proc.stderr.decode("utf-8", "replace").strip())
        return proc.stdout

    def rev_parse(self, ref: str) -> str | None:
        try:
            out = self._run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        except GitError:
            return None
        return out.decode().strip() or None

    def list_tree(self, rev: str) -> dict[str, str]:
        out = self._run("ls-tree", "-r", "-z", "--full-tree", rev)
        tree: dict[str, str] = {}
        for entry in out.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            _mode, kind, sha = meta.decode().split(" ")
            if kind == "blob":
                tree[path.decode("utf-8")] = sha
        return tree

    def read_blob(self, sha: str) -> bytes:
        return self._run("cat-file", "blob", sha)

    def checkout_worktree(self, target: Path, rev: str) -> None:
        target = Path(target)
        if (target / ".git").exists():
            self._run("checkout", "--detach", "--force", rev, cwd=target)
            self._run("clean", "-fdq", cwd=target)
            return
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._run("worktree", "prune")
        self._run("worktree", "add", "--detach", "--force", str(target), rev)

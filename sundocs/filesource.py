from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
import shutil
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("sundocs.filesource")
SKIP_DIRS = {".git", "node_modules", ".mintlify"}


def _contained(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def load_exclude_dirs(root: Path) -> tuple[str, ...]:
    """读取文档目录 docs.json 里的 sundocs.exclude。没有这项或写错时当作不排除。"""
    path = Path(root) / "docs.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return ()
    except ValueError:
        log.warning("无法解析 %s，不排除任何目录", path)
        return ()
    if not isinstance(data, dict):
        return ()
    config = data.get("sundocs")
    if not isinstance(config, dict) or "exclude" not in config:
        return ()
    raw = config.get("exclude")
    if not isinstance(raw, list):
        log.warning("docs.json 的 sundocs.exclude 必须是目录列表，已忽略")
        return ()
    found: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            log.warning("忽略无效的排除目录：%s", item)
            continue
        cleaned = item.replace("\\", "/").strip().strip("/")
        parts = [part for part in cleaned.split("/") if part not in ("", ".")]
        if not parts or any(part == ".." for part in parts) or ":" in cleaned:
            log.warning("忽略无效的排除目录：%s", item)
            continue
        found.append(posixpath.normpath("/".join(parts)))
    return tuple(dict.fromkeys(found))


def _is_excluded(rel: str, exclude: tuple[str, ...]) -> bool:
    folded = rel.casefold()
    return any(folded == item.casefold() or folded.startswith(item.casefold() + "/") for item in exclude)


def iter_files(root: Path, exclude: tuple[str, ...] = ()) -> list[str]:
    """目录里的相对路径。不进入 .git / node_modules / .mintlify 和配置排除的目录，不跟随指向目录外的链接。"""
    root = Path(root)
    if not root.is_dir():
        return []
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        if rel_dir == ".":
            rel_dir = ""
        kept: list[str] = []
        for name in dirnames:
            rel = f"{rel_dir}/{name}" if rel_dir else name
            candidate = Path(dirpath) / name
            if name in SKIP_DIRS or _is_excluded(rel, exclude) or candidate.is_symlink() or not _contained(root, candidate):
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file() or not _contained(root, path):
                continue
            found.append(path.relative_to(root).as_posix())
    return found


def read_bytes(root: Path, rel: str) -> bytes | None:
    root = Path(root)
    if not rel or "\0" in rel:
        return None
    path = root.joinpath(*Path(rel).parts)
    try:
        if path.is_symlink() or not path.is_file() or not _contained(root, path):
            return None
        return path.read_bytes()
    except OSError:
        return None


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def fingerprint(files: dict[str, str]) -> str:
    payload = "\n".join(f"{path}\t{digest}" for path, digest in sorted(files.items()))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class Snapshot:
    root: Path
    files: dict[str, str]
    revision: str
    by_sha: dict[str, str] = field(default_factory=dict)

    def read(self, digest: str) -> bytes:
        rel = self.by_sha.get(digest)
        if rel is None:
            raise FileNotFoundError(digest)
        data = read_bytes(self.root, rel)
        if data is None:
            raise FileNotFoundError(rel)
        return data

    def sync_into(self, dest: Path, prefix: str = "", hoist: tuple[str, ...] = ()) -> None:
        """把快照写到 dest。prefix 非空时，文件落到 dest/prefix/ 下；hoist 里的根文件仍写在 dest 根上。"""
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        git = dest / ".git"
        if git.is_symlink() or git.is_file():
            git.unlink()
        elif git.is_dir():
            shutil.rmtree(git)
        hoist_names = set(hoist)

        def dest_rel(rel: str) -> str:
            if prefix and rel not in hoist_names:
                return f"{prefix}/{rel}"
            return rel

        expected = {dest_rel(rel) for rel in self.files}
        dest_root = dest.resolve()
        if prefix:
            prefixed_root = dest_root / prefix
            if _contained(dest_root, prefixed_root):
                prefixed_root.mkdir(parents=True, exist_ok=True)
        for rel in self.files:
            target = dest_root.joinpath(*Path(dest_rel(rel)).parts)
            if not _contained(dest_root, target):
                continue
            data = read_bytes(self.root, rel)
            if data is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                target.unlink()
            if not target.is_file() or target.read_bytes() != data:
                target.write_bytes(data)
        for dirpath, dirnames, filenames in os.walk(dest, followlinks=False):
            dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
            for name in filenames:
                path = Path(dirpath) / name
                rel = path.relative_to(dest).as_posix()
                if rel not in expected:
                    path.unlink(missing_ok=True)
        _remove_empty_dirs(dest_root)


def _remove_empty_dirs(root: Path) -> None:
    for dirpath, _dirnames, _filenames in os.walk(root, topdown=False, followlinks=False):
        current = Path(dirpath)
        if current == root or current.name in SKIP_DIRS:
            continue
        try:
            if not any(current.iterdir()):
                current.rmdir()
        except OSError:
            pass


def published_docset(root: Path, prefix: str = ""):
    """已发布快照的文档集。prefix 是知识库路径前缀：先按去掉前缀后的路径套用排除规则，再把前缀加回去。"""
    from sundocs.docset import DocSet

    root = Path(root)
    if not root.is_dir():
        return None
    rels = iter_files(root)
    lead = f"{prefix}/" if prefix else ""
    tree: dict[str, str] = {}
    for rel in rels:
        logical = rel[len(lead) :] if lead and rel.startswith(lead) else rel
        if lead and not rel.startswith(lead):
            continue
        if logical:
            tree[logical] = logical
    ignore = ""
    ignore_rel = f"{lead}.mintignore" if lead else ".mintignore"
    data = read_bytes(root, ignore_rel)
    if data is not None:
        ignore = data.decode("utf-8", "replace")
    docs = DocSet(tree, ignore)
    return docs.prefixed(prefix) if prefix else docs


class FileSource:
    def __init__(self, root: Path):
        self.root = Path(root)

    def scan(self) -> Snapshot | None:
        if not self.root.is_dir():
            return None
        exclude = load_exclude_dirs(self.root)
        if exclude:
            log.info("排除目录：%s", "、".join(exclude))
        files: dict[str, str] = {}
        by_sha: dict[str, str] = {}
        for rel in iter_files(self.root, exclude):
            path = self.root.joinpath(*Path(rel).parts)
            digest = _digest(path)
            files[rel] = digest
            by_sha.setdefault(digest, rel)
        return Snapshot(self.root, files, fingerprint(files), by_sha)

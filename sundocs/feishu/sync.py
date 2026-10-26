from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from sundocs.docset import DocSet, extract_title
from sundocs.feishu.client import FeishuError
from sundocs.feishu.markdown import to_feishu_markdown
from sundocs.state import FeishuNode, State

TRASH_TITLE = "SunDocs 已删除"


@dataclass
class DesiredNode:
    key: str
    parent: str
    title: str
    blob: str | None


@dataclass
class FeishuReport:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    archived: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.failed


def _depth(key: str) -> int:
    return key.rstrip("/").count("/")


def _dir_key(parts: list[str]) -> str:
    return "/".join(parts) + "/" if parts else ""


def _trash_missing(client, trash_token: str) -> bool:
    try:
        client.get_node(trash_token)
    except FeishuError as exc:
        return exc.stage == "api"
    return False


def _is_top_level(key: str) -> bool:
    return "/" not in key.rstrip("/")


def _ensure_library_node(client, state: State, save: Callable[[], None], space_id: str, root_token: str, title: str) -> str:
    """根节点下标题为别名原文的父节点。已有则沿用（标题变了就改名），被删了就重建。"""
    token = state.feishu_library_token
    if token:
        try:
            client.get_node(token)
        except FeishuError as exc:
            if exc.stage != "api":
                raise
            token = None
            state.feishu_library_migrated = False
        else:
            if state.feishu_library_title != title:
                client.update_title(space_id, token, title)
                state.feishu_library_title = title
                save()
            return token
    created = client.create_node(space_id, root_token, title)
    state.feishu_library_token = created["node_token"]
    state.feishu_library_title = title
    state.feishu_library_migrated = False
    save()
    return created["node_token"]


def _reparent_existing(client, state: State, space_id: str, library_token: str, desired: dict[str, DesiredNode], report: FeishuReport) -> bool:
    """把升级前直接挂在根上的节点挪到别名节点下面。只挪仍然要保留的顶层节点。"""
    ok = True
    keys = [key for key in state.feishu if _is_top_level(key) and key in desired]
    for key in sorted(keys, key=lambda item: (_depth(item), item)):
        try:
            client.move_node(space_id, state.feishu[key].node_token, library_token)
        except FeishuError as exc:
            report.failed[key] = str(exc)
            ok = False
    return ok


def desired_nodes(
    docs: DocSet, known: dict[str, FeishuNode], read_text: Callable[[str], str]
) -> dict[str, DesiredNode]:
    nodes: dict[str, DesiredNode] = {}
    for path in sorted(docs.docs):
        parts = path.split("/")
        for depth in range(1, len(parts)):
            key = _dir_key(parts[:depth])
            nodes.setdefault(key, DesiredNode(key, _dir_key(parts[: depth - 1]), parts[depth - 1], None))
    for path in sorted(docs.docs):
        blob = docs.docs[path]
        parts = path.split("/")
        stem = parts[-1].rsplit(".", 1)[0]
        if len(parts) > 1 and stem == "index":
            nodes[_dir_key(parts[:-1])].blob = blob
            continue
        previous = known.get(path)
        title = previous.title if previous and previous.blob == blob else extract_title(read_text(blob), path)
        nodes[path] = DesiredNode(path, _dir_key(parts[:-1]), title, blob)
    return nodes


def sync_feishu(
    client,
    state: State,
    docs: DocSet,
    read_blob: Callable[[str], bytes],
    save: Callable[[], None],
    space_id: str,
    root_token: str,
    library_title: str,
) -> FeishuReport:
    report = FeishuReport()
    if state.feishu_root != root_token:
        state.feishu = {}
        state.feishu_trash_token = None
        state.feishu_root = root_token
        state.feishu_library_token = None
        state.feishu_library_title = None
        state.feishu_library_migrated = False
        save()

    def read_text(blob: str) -> str:
        return read_blob(blob).decode("utf-8", "replace")

    desired = desired_nodes(docs, state.feishu, read_text)
    try:
        library_token = _ensure_library_node(client, state, save, space_id, root_token, library_title)
    except FeishuError as exc:
        report.failed[library_title or "/"] = str(exc)
        return report
    if not state.feishu_library_migrated:
        if _reparent_existing(client, state, space_id, library_token, desired, report):
            state.feishu_library_migrated = True
            save()
    blocked: set[str] = set()

    for key in sorted(desired, key=lambda k: (_depth(k), k)):
        node = desired[key]
        if node.parent in blocked:
            blocked.add(key)
            report.failed[key] = "上级节点同步失败"
            continue
        parent_token = library_token if node.parent == "" else state.feishu[node.parent].node_token
        try:
            current = state.feishu.get(key)
            if current is None:
                created = client.create_node(space_id, parent_token, node.title)
                current = FeishuNode(created["node_token"], created["obj_token"], node.title, None)
                state.feishu[key] = current
                save()
                report.created.append(key)
            if current.title != node.title:
                client.update_title(space_id, current.node_token, node.title)
                current.title = node.title
                save()
            wanted = node.blob or ""
            if current.blob != wanted:
                markdown = to_feishu_markdown(read_text(node.blob)) if node.blob else ""
                client.replace_document(current.obj_token, markdown)
                current.blob = wanted
                save()
                report.updated.append(key)
        except FeishuError as exc:
            report.failed[key] = str(exc)
            if key not in state.feishu:
                blocked.add(key)

    stale = [key for key in state.feishu if key not in desired]
    trash_error: str | None = None
    for key in sorted(stale, key=lambda k: (_depth(k), k), reverse=True):
        if trash_error is not None:
            report.failed[key] = trash_error
            continue
        if state.feishu_trash_token is None:
            try:
                trash = client.create_node(space_id, root_token, TRASH_TITLE)
            except FeishuError as exc:
                trash_error = f"创建回收站节点失败：{exc}"
                report.failed[key] = trash_error
                continue
            state.feishu_trash_token = trash["node_token"]
            save()
        try:
            client.move_node(space_id, state.feishu[key].node_token, state.feishu_trash_token)
        except FeishuError as exc:
            report.failed[key] = str(exc)
            if _trash_missing(client, state.feishu_trash_token):
                state.feishu_trash_token = None
                save()
            continue
        del state.feishu[key]
        save()
        report.archived.append(key)
    return report

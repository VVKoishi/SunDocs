from __future__ import annotations

from dataclasses import dataclass

from sundocs.feishu.client import FeishuError

SCOPE_MISSING_CODE = 99991672

HINTS = {
    "network": "无法连接飞书开放平台，请检查本机网络或代理",
    "credentials": "FEISHU_APP_ID 或 FEISHU_APP_SECRET 无效",
    "scope": "应用缺少接口权限：请在飞书开发者后台开通 wiki:wiki 与 docx:document，并发布新版本",
    "root": "无法读取根节点：请确认 FEISHU_ROOT_NODE_TOKEN 正确，且应用已被加入该知识空间",
    "write": "应用对根节点没有编辑权限：请在知识空间成员设置中给应用可编辑权限",
}


@dataclass
class FeishuCheck:
    ok: bool
    stage: str
    reason: str = ""
    space_id: str | None = None


def _failure(stage: str, exc: FeishuError) -> FeishuCheck:
    if exc.code == SCOPE_MISSING_CODE:
        stage = "scope"
    return FeishuCheck(False, stage, f"{HINTS[stage]}（飞书返回：{exc}）")


def self_check(client, root_token: str) -> FeishuCheck:
    if not root_token:
        return FeishuCheck(False, "config", "未配置 FEISHU_ROOT_NODE_TOKEN（知识库根节点 token）")
    try:
        client.authenticate()
    except FeishuError as exc:
        return _failure(exc.stage, exc)
    try:
        node = client.get_node(root_token)
    except FeishuError as exc:
        return _failure("root", exc)
    try:
        client.update_title(node["space_id"], root_token, node["title"])
    except FeishuError as exc:
        return _failure("write", exc)
    return FeishuCheck(True, "ok", space_id=node["space_id"])

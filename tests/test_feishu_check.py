from sundocs.feishu.check import self_check
from sundocs.feishu.client import FeishuError


class StubClient:
    def __init__(self, auth=None, node=None, write=None):
        self.auth, self.node, self.write = auth, node, write

    def authenticate(self):
        if self.auth:
            raise self.auth

    def get_node(self, token):
        if self.node:
            raise self.node
        return {"space_id": "sp", "title": "根", "node_token": token, "obj_token": "o"}

    def update_title(self, space_id, node_token, title):
        if self.write:
            raise self.write


def test_ok():
    check = self_check(StubClient(), "root")
    assert check.ok and check.space_id == "sp" and check.stage == "ok"


def test_missing_root_token():
    check = self_check(StubClient(), "")
    assert not check.ok and check.stage == "config" and "FEISHU_ROOT_NODE_TOKEN" in check.reason


def test_network_and_credentials():
    check = self_check(StubClient(auth=FeishuError("network", None, "timeout")), "root")
    assert check.stage == "network" and "无法连接飞书" in check.reason
    check = self_check(StubClient(auth=FeishuError("credentials", 10014, "bad secret")), "root")
    assert check.stage == "credentials" and "FEISHU_APP_SECRET" in check.reason and "10014" in check.reason


def test_scope_root_and_write():
    check = self_check(StubClient(node=FeishuError("api", 99991672, "scope wiki:wiki required")), "root")
    assert check.stage == "scope" and "wiki:wiki" in check.reason
    check = self_check(StubClient(node=FeishuError("api", 131005, "not found")), "root")
    assert check.stage == "root" and "知识空间" in check.reason
    check = self_check(StubClient(write=FeishuError("api", 131006, "no perm")), "root")
    assert check.stage == "write" and "编辑权限" in check.reason

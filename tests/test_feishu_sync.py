from fakes import FakeFeishu

from sundocs.docset import DocSet
from sundocs.feishu.client import FeishuError
from sundocs.feishu.sync import TRASH_TITLE, sync_feishu
from sundocs.gitrepo import GitRepo
from sundocs.state import FeishuNode, State


def run(fake, state, docs_repo, root="root"):
    rev = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    docs = DocSet.from_repo(repo, rev)
    return sync_feishu(fake, state, docs, repo.read_blob, lambda: None, "space", root)


def seed(docs_repo):
    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n# Home")
    docs_repo.write("guides/index.md", "# 指南")
    docs_repo.write("guides/start.mdx", "---\ntitle: 快速开始\n---\n<Note>\nhi\n</Note>")
    docs_repo.write("guides/deep/a.md", "# A")


def test_initial_sync_builds_hierarchy(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    report = run(fake, state, docs_repo)
    assert report.ok
    assert fake.children("root") == ["guides", "首页"]
    guides = fake.token_of("guides")
    assert fake.children(guides) == ["deep", "快速开始"]
    assert fake.children(fake.token_of("deep")) == ["a"]
    assert fake.docs[fake.nodes[guides]["obj"]] == "# 指南\n"
    start_doc = fake.docs[fake.nodes[fake.token_of("快速开始")]["obj"]]
    assert start_doc.startswith("```mdx\n<Note>")


def test_only_changed_page_is_rewritten(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    run(fake, state, docs_repo)
    fake.calls.clear()
    docs_repo.write("guides/start.mdx", "---\ntitle: 快速开始\n---\n正文 v2")
    report = run(fake, state, docs_repo)
    assert report.ok
    assert fake.calls == [("write", state.feishu["guides/start.mdx"].obj_token)]


def test_title_change_updates_node_title(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    run(fake, state, docs_repo)
    docs_repo.write("guides/start.mdx", "---\ntitle: 新手入门\n---\n正文")
    run(fake, state, docs_repo)
    assert ("title", "新手入门") in fake.calls
    assert fake.children(fake.token_of("guides")) == ["deep", "新手入门"]


def test_deleted_page_and_empty_dir_are_archived(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    run(fake, state, docs_repo)
    docs_repo.delete("guides/deep/a.md")
    report = run(fake, state, docs_repo)
    assert report.archived == ["guides/deep/a.md", "guides/deep/"]
    trash = fake.token_of(TRASH_TITLE)
    assert fake.children(trash) == ["a", "deep"]
    assert fake.children(fake.token_of("guides")) == ["快速开始"]
    assert "guides/deep/" not in state.feishu


def test_manually_deleted_trash_is_recreated(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    run(fake, state, docs_repo)
    docs_repo.delete("guides/deep/a.md")
    run(fake, state, docs_repo)
    old_trash = state.feishu_trash_token
    fake.delete_node(old_trash)

    docs_repo.delete("guides/start.mdx")
    report = run(fake, state, docs_repo)
    assert "guides/start.mdx" in report.failed
    assert state.feishu_trash_token is None
    assert "guides/start.mdx" in state.feishu

    report = run(fake, state, docs_repo)
    assert report.ok and report.archived == ["guides/start.mdx"]
    assert state.feishu_trash_token not in (None, old_trash)
    assert fake.children(state.feishu_trash_token) == ["快速开始"]


def test_move_failure_keeps_trash_when_trash_still_exists(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    run(fake, state, docs_repo)
    docs_repo.delete("guides/deep/a.md")
    run(fake, state, docs_repo)
    trash = state.feishu_trash_token

    def broken_move(space_id, node_token, target):
        raise FeishuError("api", 131006, "permission denied")

    fake.move_node = broken_move
    docs_repo.delete("guides/start.mdx")
    report = run(fake, state, docs_repo)
    assert "guides/start.mdx" in report.failed
    assert state.feishu_trash_token == trash


def test_trash_creation_failure_is_tried_once(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    run(fake, state, docs_repo)
    fake.fail_titles = {TRASH_TITLE}
    fake.create_attempts.clear()
    docs_repo.delete("guides/deep/a.md")
    report = run(fake, state, docs_repo)
    assert set(report.failed) == {"guides/deep/a.md", "guides/deep/"}
    assert fake.create_attempts == [TRASH_TITLE]
    assert state.feishu_trash_token is None


def test_parent_failure_blocks_children_then_recovers(docs_repo):
    seed(docs_repo)
    fake, state = FakeFeishu(), State()
    fake.fail_titles = {"guides"}
    report = run(fake, state, docs_repo)
    assert set(report.failed) == {"guides/", "guides/deep/", "guides/start.mdx", "guides/deep/a.md"}
    assert report.failed["guides/start.mdx"] == "上级节点同步失败"
    assert fake.children("root") == ["首页"]

    fake.fail_titles = set()
    assert run(fake, state, docs_repo).ok
    assert fake.children("root") == ["guides", "首页"]


def test_root_change_resets_state(docs_repo):
    seed(docs_repo)
    fake = FakeFeishu()
    state = State(feishu_root="old-root", feishu={"index.mdx": FeishuNode("x", "y", "首页", "b")})
    run(fake, state, docs_repo, root="root")
    assert state.feishu_root == "root"
    assert fake.children("root") == ["guides", "首页"]

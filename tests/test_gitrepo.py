from sundocs.gitrepo import GitRepo


def test_rev_parse_branch_and_missing(docs_repo):
    docs_repo.write("index.mdx", "# Home")
    rev = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    assert repo.rev_parse("main") == rev
    assert repo.rev_parse("nope") is None


def test_list_tree_and_read_blob(docs_repo):
    docs_repo.write("index.mdx", "# Home")
    docs_repo.write("指南/开始.md", "# 开始")
    rev = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    tree = repo.list_tree(rev)
    assert set(tree) == {"index.mdx", "指南/开始.md"}
    assert repo.read_blob(tree["指南/开始.md"]).decode("utf-8") == "# 开始"


def test_worktree_follows_revision_and_ignores_uncommitted(docs_repo, tmp_path):
    docs_repo.write("index.mdx", "# v1")
    docs_repo.write("old.md", "old")
    first = docs_repo.commit()
    repo = GitRepo(docs_repo.path)
    publish = tmp_path / "publish"

    repo.checkout_worktree(publish, first)
    assert (publish / "index.mdx").read_text(encoding="utf-8") == "# v1"

    docs_repo.write("index.mdx", "# v2")
    docs_repo.delete("old.md")
    second = docs_repo.commit()
    docs_repo.write("index.mdx", "# draft")

    repo.checkout_worktree(publish, second)
    assert (publish / "index.mdx").read_text(encoding="utf-8") == "# v2"
    assert not (publish / "old.md").exists()


def test_git_commands_never_open_a_console_window(tmp_path, monkeypatch):
    """后台进程（pythonw）自己没有控制台，不加 CREATE_NO_WINDOW 的话每条 git 命令都会弹出一个窗口。"""
    import subprocess

    from sundocs.gitrepo import GitRepo

    seen = []
    real_run = subprocess.run

    def spy(argv, **kwargs):
        seen.append(kwargs.get("creationflags", 0))
        return real_run(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    GitRepo(tmp_path).rev_parse("main")
    assert seen and all(flags & 0x08000000 for flags in seen)

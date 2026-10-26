from sundocs.docset import DocSet, extract_title
from sundocs.gitrepo import GitRepo

TREE = {
    "docs.json": "s0",
    "index.mdx": "s1",
    "guides/start.mdx": "s2",
    "guides/start.md": "s3",
    "guides/index.md": "s4",
    "snippets/note.mdx": "s5",
    "node_modules/x/readme.md": "s6",
    "drafts/wip.mdx": "s7",
    "images/a.png": "s8",
}


def test_filters_docs_and_mintignore():
    docs = DocSet(TREE, mintignore="# 草稿\ndrafts/\n")
    assert set(docs.docs) == {"index.mdx", "guides/start.mdx", "guides/start.md", "guides/index.md"}


def test_resolve_site_path():
    docs = DocSet(TREE)
    assert docs.resolve_site_path("/") == "index.mdx"
    assert docs.resolve_site_path("/guides/start") == "guides/start.mdx"
    assert docs.resolve_site_path("/guides") == "guides/index.md"
    assert docs.resolve_site_path("guides/start.md") == "guides/start.md"
    assert docs.resolve_site_path("/guides/start?x=1") == "guides/start.mdx"
    assert docs.resolve_site_path("/../secret") is None
    assert docs.resolve_site_path("/missing") is None
    assert docs.resolve_site_path("/snippets/note") is None
    encoded = "/%E8%83%8C%E5%8C%85%E9%81%93%E5%85%B7%E5%AE%B9%E5%99%A8%E8%BD%AC%E7%A7%BB%E8%A7%84%E5%88%99"
    chinese = DocSet({"背包道具容器转移规则.md": "s9"})
    assert chinese.resolve_site_path(encoded) == "背包道具容器转移规则.md"
    assert chinese.resolve_site_path("/背包道具容器转移规则") == "背包道具容器转移规则.md"
    assert docs.resolve_site_path("/%2e%2e/secret") is None


def test_get_normalizes_separators():
    docs = DocSet(TREE)
    assert docs.get("guides\\start.mdx") == "s2"
    assert docs.get("/guides/start.mdx") == "s2"
    assert docs.get("../index.mdx") is None


def test_extract_title():
    assert extract_title("---\r\ntitle: 快速开始\r\n---\r\n# x", "guides/start.mdx") == "快速开始"
    assert extract_title("\ufeff---\ntitle: '首页'\n---\n", "index.mdx") == "首页"
    assert extract_title("# 无 frontmatter", "guides/start.mdx") == "start"
    assert extract_title("---\ntitle: [坏的\n---\n", "a/b.md") == "b"


def test_from_repo_reads_mintignore(docs_repo):
    docs_repo.write(".mintignore", "drafts/\n")
    docs_repo.write("index.mdx", "# Home")
    docs_repo.write("drafts/wip.mdx", "# WIP")
    rev = docs_repo.commit()
    docs = DocSet.from_repo(GitRepo(docs_repo.path), rev)
    assert set(docs.docs) == {"index.mdx"}

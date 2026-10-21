import pytest

from sundocs.gitrepo import GitRepo
from sundocs.knowledge import MAX_READ_CHARS, KnowledgeBase


@pytest.fixture
def kb(docs_repo):
    docs_repo.write("index.mdx", "---\ntitle: 首页\n---\n欢迎")
    docs_repo.write("guides/start.md", "# Start\n\n安装步骤")
    docs_repo.write("guides/入门/配置.mdx", "# 配置")
    docs_repo.write("docs.json", '{"name": "x"}')
    docs_repo.write("snippets/part.mdx", "片段")
    docs_repo.write("data/long.md", "字" * (MAX_READ_CHARS * 2 + 10))
    (docs_repo.path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe\x00")
    docs_repo.git("add", "-A")
    rev = docs_repo.commit()
    return KnowledgeBase(GitRepo(docs_repo.path), rev)


def test_list_returns_every_tracked_file_sorted(kb):
    result = kb.list_files()
    paths = [f["path"] for f in result["files"]]
    assert paths == sorted(paths, key=str.casefold)
    assert {"index.mdx", "guides/start.md", "guides/入门/配置.mdx", "docs.json", "snippets/part.mdx", "logo.png"} <= set(paths)
    assert result["total"] == len(paths) and result["truncated"] is False
    assert {f["path"]: f["type"] for f in result["files"]}["guides/start.md"] == "doc"
    assert {f["path"]: f["type"] for f in result["files"]}["docs.json"] == "file"


def test_list_with_prefix_and_limit(kb):
    guides = kb.list_files("guides")
    assert [f["path"] for f in guides["files"]] == ["guides/start.md", "guides/入门/配置.mdx"]
    assert kb.list_files("guides/")["total"] == 2
    assert kb.list_files("guides\\入门")["files"][0]["path"] == "guides/入门/配置.mdx"
    limited = kb.list_files("", limit=2)
    assert len(limited["files"]) == 2 and limited["truncated"] is True and limited["total"] > 2
    assert kb.list_files("nothing-here") == {"files": [], "total": 0, "truncated": False}


def test_read_returns_text_with_title_for_docs(kb):
    doc = kb.read_file("index.mdx")
    assert doc["path"] == "index.mdx" and doc["title"] == "首页" and "欢迎" in doc["content"]
    assert doc["next_offset"] is None and doc["total_chars"] == len(doc["content"])
    other = kb.read_file("docs.json")
    assert other["content"] == '{"name": "x"}' and "title" not in other


def test_read_accepts_equivalent_spellings_of_a_path(kb):
    for spelling in ("guides/start.md", "/guides/start.md", "guides\\start.md", "./guides/start.md", " guides//start.md "):
        assert kb.read_file(spelling)["path"] == "guides/start.md", spelling


def test_long_files_are_paged(kb):
    first = kb.read_file("data/long.md")
    assert len(first["content"]) == MAX_READ_CHARS and first["next_offset"] == MAX_READ_CHARS
    second = kb.read_file("data/long.md", offset=first["next_offset"])
    third = kb.read_file("data/long.md", offset=second["next_offset"])
    assert third["next_offset"] is None and len(third["content"]) == 10
    assert kb.read_file("data/long.md", offset=10**9)["content"] == ""
    assert kb.read_file("data/long.md", offset=-5)["content"] == first["content"]  # 负数当 0


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "guides/../../secret.txt",
        "..\\secret.txt",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "C:\\Windows\\win.ini",
        "\\\\server\\share\\x",
        "guides/start.md/../../../x",
        ".git/config",
        ".git/HEAD",
        "%2e%2e/secret",
        "guides/start.md\0.png",
        "",
        ".",
        "..",
        "nope.md",
    ],
)
def test_nothing_outside_the_tracked_tree_can_be_read(kb, path):
    result = kb.read_file(path)
    assert result.get("error") and "content" not in result


def test_listing_cannot_escape_either(kb):
    for prefix in ("..", "../", "C:/", "/etc", "..\\.."):
        assert kb.list_files(prefix)["files"] == []


def test_binary_files_are_listed_but_not_readable(kb):
    assert "logo.png" in [f["path"] for f in kb.list_files()["files"]]
    result = kb.read_file("logo.png")
    assert "二进制" in result["error"]


def test_read_only_surface(kb):
    public = {name for name in dir(kb) if not name.startswith("_")}
    assert public == {"list_files", "read_file", "paths"}  # 没有任何写入、删除、执行类方法

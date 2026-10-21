from sundocs.chunking import Chunk, chunk_markdown


def test_sections_and_heading_path():
    text = (
        "---\ntitle: 开始\n---\nimport X from '/snippets/x.mdx'\n\n简介段落\n\n"
        "# 安装\n\n通用步骤\n\n## Windows\n\n运行 setup.exe\n\n## macOS\n\n运行 brew\n\n# 常见问题\n\n无\n"
    )
    assert chunk_markdown(text) == [
        Chunk("", "简介段落"),
        Chunk("安装", "通用步骤"),
        Chunk("安装 > Windows", "运行 setup.exe"),
        Chunk("安装 > macOS", "运行 brew"),
        Chunk("常见问题", "无"),
    ]


def test_component_tags_removed_text_kept():
    text = '## 提示\n<Note>\n  注意 **加粗**\n</Note>\n<Card title="a" />\n尾'
    assert chunk_markdown(text) == [Chunk("提示", "注意 **加粗**\n\n尾")]


def test_code_fence_untouched():
    text = "# 代码\n```md\n# 不是标题\n<Note>原样</Note>\n```\n"
    assert chunk_markdown(text) == [Chunk("代码", "```md\n# 不是标题\n<Note>原样</Note>\n```")]


def test_long_section_split_by_paragraph_then_hard():
    text = "# 长\n\n" + "\n\n".join(["a" * 500, "b" * 500, "c" * 500])
    assert chunk_markdown(text) == [Chunk("长", "a" * 500 + "\n\n" + "b" * 500), Chunk("长", "c" * 500)]
    assert [len(c.text) for c in chunk_markdown("# 长\n\n" + "d" * 2500)] == [1200, 1200, 100]


def test_h4_is_plain_text():
    assert chunk_markdown("# 标题\n#### 小节\n内容") == [Chunk("标题", "#### 小节\n内容")]


def test_empty_document():
    assert chunk_markdown("---\ntitle: 空\n---\n") == []
    assert chunk_markdown("# 只有标题\n") == []

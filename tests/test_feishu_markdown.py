from sundocs.feishu.markdown import to_feishu_markdown


def test_strips_frontmatter_and_imports():
    text = "---\ntitle: 开始\n---\nimport X from '/snippets/x.mdx'\n\n# 开始\n"
    assert to_feishu_markdown(text) == "# 开始\n"


def test_wraps_component_block():
    text = "前文\n<Note>\n  注意 **加粗**\n</Note>\n后文"
    assert to_feishu_markdown(text) == "前文\n```mdx\n<Note>\n  注意 **加粗**\n</Note>\n```\n后文\n"


def test_nested_same_name_components():
    text = "<Tabs>\n<Tab title=\"a\">\n<Tabs>\n<Tab title=\"b\">x</Tab>\n</Tabs>\n</Tab>\n</Tabs>\n尾"
    out = to_feishu_markdown(text)
    assert out.startswith("```mdx\n<Tabs>")
    assert out.endswith("</Tabs>\n```\n尾\n")
    assert out.count("```") == 2


def test_self_closing_single_and_multiline():
    assert to_feishu_markdown('<Card title="a" />\n正文') == '```mdx\n<Card title="a" />\n```\n正文\n'
    text = '<Card\n  title="a"\n  href="/x"\n/>\n正文'
    assert to_feishu_markdown(text) == '```mdx\n<Card\n  title="a"\n  href="/x"\n/>\n```\n正文\n'


def test_component_containing_code_block_uses_longer_fence():
    text = "<CodeGroup>\n```bash\nnpm i\n```\n</CodeGroup>\n后文"
    assert to_feishu_markdown(text) == "````mdx\n<CodeGroup>\n```bash\nnpm i\n```\n</CodeGroup>\n````\n后文\n"


def test_multiline_import_skipped():
    text = "import {\n  A,\n  B,\n} from 'x'\n\n# T"
    assert to_feishu_markdown(text) == "# T\n"


def test_multiline_export_skipped():
    text = "export const X = () => (\n  <div>{[1, 2]}</div>\n)\n\n正文"
    assert to_feishu_markdown(text) == "正文\n"


def test_unbalanced_brackets_in_string_end_esm_at_blank_line():
    text = 'export const face = ":-("\n\n# T\n\n正文'
    assert to_feishu_markdown(text) == "# T\n\n正文\n"


def test_code_fence_untouched():
    text = "```tsx\n<Note>不是组件</Note>\nimport x from 'y'\n![a](b.png)\n```\n"
    assert to_feishu_markdown(text) == text


def test_images_become_links_and_crlf_normalized():
    assert to_feishu_markdown("看图\r\n![架构图](/images/a.png)\r\n") == "看图\n[图片：架构图](/images/a.png)\n"
    assert to_feishu_markdown("![](/images/a.png)") == "[图片：/images/a.png](/images/a.png)\n"


def test_empty():
    assert to_feishu_markdown("---\ntitle: 空\n---\n") == ""

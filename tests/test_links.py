from sundocs.links import rewrite_text

DOCS = ["guides/start.md", "guides/other.md"]


def test_root_absolute_doc_links_gain_the_prefix_and_relative_links_stay():
    text = "See [other](/guides/other) and [file](/guides/other.md) and [rel](other.md).\n"
    updated = rewrite_text(text, "Team_Docs", DOCS)
    assert updated == (
        "See [other](/Team_Docs/guides/other) and [file](/Team_Docs/guides/other.md) and [rel](other.md).\n"
    )
    assert rewrite_text(updated, "Team_Docs", DOCS) == updated


def test_assets_fences_and_external_links_are_left_alone():
    text = (
        "```\n](/guides/start)\n```\n"
        '[icon](/sun-favicon.svg)\n<a href="https://example.com/guides/start">x</a>\n'
        'href="//cdn.example/guides/start"\n'
    )
    assert rewrite_text(text, "Team_Docs", DOCS) == text

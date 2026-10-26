import json

from sundocs.branding import FAVICON_NAME, SITE_NAME, apply_branding
from sundocs.titles import ensure_titles, hide_duplicate_headings


def put(root, rel, text, newline=None):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def test_title_is_the_file_name_without_extension(tmp_path):
    a = put(tmp_path, "specs/2026-10-13-widget-item-interaction-design.md", "# 正文\n\n内容")
    ensure_titles(tmp_path, ["specs/2026-10-13-widget-item-interaction-design.md"])
    assert a.read_text(encoding="utf-8") == '---\ntitle: "2026-10-13-widget-item-interaction-design"\n---\n\n# 正文\n\n内容'


def test_frontmatter_without_title_gets_one(tmp_path):
    a = put(tmp_path, "a.mdx", "---\ndescription: x\n---\n正文")
    ensure_titles(tmp_path, ["a.mdx"])
    assert a.read_text(encoding="utf-8") == '---\ntitle: "a"\ndescription: x\n---\n正文'


def test_existing_title_or_sidebar_title_is_kept(tmp_path):
    a = put(tmp_path, "a.md", "---\ntitle: 快速开始\n---\n正文")
    b = put(tmp_path, "b.md", "---\nsidebarTitle: 短名\n---\n正文")
    before = (a.read_bytes(), b.read_bytes())
    assert ensure_titles(tmp_path, ["a.md", "b.md"]) == 0
    assert (a.read_bytes(), b.read_bytes()) == before


def test_idempotent_and_counts_changed_files(tmp_path):
    put(tmp_path, "a.md", "正文")
    assert ensure_titles(tmp_path, ["a.md"]) == 1
    assert ensure_titles(tmp_path, ["a.md"]) == 0


def test_crlf_and_bom_are_preserved(tmp_path):
    a = put(tmp_path, "a.md", "\ufeff---\r\ndescription: x\r\n---\r\n正文\r\n")
    b = put(tmp_path, "b.md", "第一行\r\n第二行\r\n")
    ensure_titles(tmp_path, ["a.md", "b.md"])
    assert a.read_bytes() == '\ufeff---\r\ntitle: "a"\r\ndescription: x\r\n---\r\n正文\r\n'.encode("utf-8")
    assert b.read_bytes() == '---\r\ntitle: "b"\r\n---\r\n\r\n第一行\r\n第二行\r\n'.encode("utf-8")


def test_broken_frontmatter_and_missing_files_are_skipped(tmp_path):
    a = put(tmp_path, "a.md", "---\ntitle: [oops\n---\n正文")
    before = a.read_bytes()
    assert ensure_titles(tmp_path, ["a.md", "nope.md"]) == 0
    assert a.read_bytes() == before


def test_matching_first_heading_is_hidden_from_the_published_page(tmp_path):
    page = put(tmp_path, "背包道具/背包道具容器转移规则.md", "# 背包道具容器转移规则\n\n## 1. 道具类别总表\n")
    ensure_titles(tmp_path, ["背包道具/背包道具容器转移规则.md"])
    assert hide_duplicate_headings(tmp_path, ["背包道具/背包道具容器转移规则.md"]) == 1
    text = page.read_text(encoding="utf-8")
    assert text == '---\ntitle: "背包道具容器转移规则"\n---\n\n## 1. 道具类别总表\n'
    assert hide_duplicate_headings(tmp_path, ["背包道具/背包道具容器转移规则.md"]) == 0


def test_different_first_heading_stays(tmp_path):
    page = put(tmp_path, "notes.md", "# 另一标题\n\n正文\n")
    ensure_titles(tmp_path, ["notes.md"])
    assert hide_duplicate_headings(tmp_path, ["notes.md"]) == 0
    assert "# 另一标题" in page.read_text(encoding="utf-8")


def test_special_characters_in_file_names_stay_valid_yaml(tmp_path):
    a = put(tmp_path, "it's #1 [draft].md", "正文")
    ensure_titles(tmp_path, ["it's #1 [draft].md"])
    text = a.read_text(encoding="utf-8")
    import yaml

    assert yaml.safe_load(text.split("---")[1]) == {"title": "it's #1 [draft]"}


def write_json(tmp_path, data, bom=False):
    (tmp_path / "docs.json").write_text(("\ufeff" if bom else "") + json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_branding_sets_site_name_and_favicon_and_drops_logo(tmp_path):
    write_json(tmp_path, {"name": "Handbook 知识库", "logo": {"light": "/a.svg", "dark": "/b.svg"}, "favicon": "/x.png", "theme": "mint"}, bom=True)
    assert apply_branding(tmp_path) == []
    data = json.loads((tmp_path / "docs.json").read_text(encoding="utf-8"))
    assert data == {"name": SITE_NAME, "favicon": "/" + FAVICON_NAME, "theme": "mint"}
    assert SITE_NAME == "SunDocs"
    assert not (tmp_path / "docs.json").read_bytes().startswith(b"\xef\xbb\xbf")


def test_branding_is_idempotent_and_skips_bad_files(tmp_path):
    assert apply_branding(tmp_path) == []  # 没有 docs.json
    (tmp_path / "docs.json").write_text("{bad", encoding="utf-8")
    assert apply_branding(tmp_path) == []
    assert (tmp_path / "docs.json").read_text(encoding="utf-8") == "{bad"
    write_json(tmp_path, {"name": "x"})
    apply_branding(tmp_path)
    first = (tmp_path / "docs.json").read_bytes()
    apply_branding(tmp_path)
    assert (tmp_path / "docs.json").read_bytes() == first

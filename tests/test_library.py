import json

from sundocs.library import library_names, path_slug


def test_display_alias_does_not_change_the_folder_prefix(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "docs.json").write_text(
        json.dumps({"sundocs": {"tabs": [{"path": ".", "name": "SunGame Docs"}, "guides"]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert library_names(root, root.name) == ("docs", "docs")


def test_missing_name_uses_the_folder_name(tmp_path):
    root = tmp_path / "handbook"
    root.mkdir()
    (root / "docs.json").write_text(json.dumps({"sundocs": {"tabs": ["."]}}), encoding="utf-8")
    assert library_names(root, root.name) == ("handbook", "handbook")


def test_no_docs_json_uses_the_folder_name(tmp_path):
    root = tmp_path / "Field Notes"
    root.mkdir()
    assert library_names(root, root.name) == ("Field Notes", "Field_Notes")
    assert path_slug("a/b") == "a_b"
    assert path_slug("bad:name") == ""

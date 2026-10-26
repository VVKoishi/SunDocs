from sundocs.filesource import FileSource, published_docset


def test_sync_into_prefix_hoists_docs_json_and_drops_old_root_copies(tmp_path):
    src = tmp_path / "src"
    (src / "guides").mkdir(parents=True)
    (src / "docs.json").write_text("{}", encoding="utf-8")
    (src / "guides" / "start.md").write_text("# Start", encoding="utf-8")
    snap = FileSource(src).scan()
    dest = tmp_path / "publish"
    (dest / "guides").mkdir(parents=True)
    (dest / "guides" / "start.md").write_text("old", encoding="utf-8")
    snap.sync_into(dest, prefix="Team_Docs", hoist=("docs.json",))
    assert (dest / "docs.json").read_text(encoding="utf-8") == "{}"
    assert not (dest / "Team_Docs" / "docs.json").exists()
    assert (dest / "Team_Docs" / "guides" / "start.md").read_text(encoding="utf-8") == "# Start"
    assert not (dest / "guides").exists()


def test_published_docset_prefix_rejects_old_paths_and_snippets(tmp_path):
    root = tmp_path / "snap"
    (root / "Team_Docs" / "guides").mkdir(parents=True)
    (root / "Team_Docs" / "snippets").mkdir()
    (root / "Team_Docs" / "guides" / "start.md").write_text("# Start", encoding="utf-8")
    (root / "Team_Docs" / "snippets" / "note.md").write_text("secret", encoding="utf-8")
    (root / "guides").mkdir()
    (root / "guides" / "start.md").write_text("old", encoding="utf-8")
    docs = published_docset(root, "Team_Docs")
    assert docs.resolve_site_path("/Team_Docs/guides/start") == "Team_Docs/guides/start.md"
    assert docs.resolve_site_path("/guides/start") is None
    assert docs.resolve_site_path("/Team_Docs/snippets/note") is None

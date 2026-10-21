from sundocs.widget import LOADER_NAME, install_loader


def test_install_loader_writes_packaged_file(tmp_path):
    install_loader(tmp_path)
    text = (tmp_path / LOADER_NAME).read_text(encoding="utf-8")
    assert LOADER_NAME == "sun-loader.js"
    assert "/sun/static/widget/sun-widget.js" in text
    assert "execCommand" in text


def test_install_loader_skips_missing_dir(tmp_path):
    install_loader(tmp_path / "missing")
    assert not (tmp_path / "missing").exists()


def test_install_assets_writes_style_and_favicon_without_rewriting_unchanged(tmp_path):
    from sundocs.widget import FAVICON_NAME, STYLE_NAME, install_assets

    install_assets(tmp_path)
    assert "text-overflow: ellipsis" in (tmp_path / STYLE_NAME).read_text(encoding="utf-8")
    assert "<svg" in (tmp_path / FAVICON_NAME).read_text(encoding="utf-8")
    stamp = (tmp_path / STYLE_NAME).stat().st_mtime_ns
    install_assets(tmp_path)
    assert (tmp_path / STYLE_NAME).stat().st_mtime_ns == stamp

from helpers import make_settings

from sundocs.caddy import render_caddyfile


def test_http_routes(tmp_path):
    text = render_caddyfile(make_settings(tmp_path, tmp_path))
    assert "http://:8000 {" in text
    assert "handle /sun/sync* {\n\t\trespond 403\n\t}" in text
    assert "handle /mcp* {\n\t\treverse_proxy 127.0.0.1:8765 {\n\t\t\tflush_interval -1" in text
    assert "handle /sun/* {\n\t\treverse_proxy 127.0.0.1:8765 {\n\t\t\tflush_interval -1" in text
    assert "@markdown path_regexp ^/.+\\.md$" in text
    assert "rewrite * /sun/raw{path}" in text
    assert "handle {\n\t\treverse_proxy 127.0.0.1:3333\n\t}" in text
    assert "tls internal" not in text
    assert "auto_https" not in text
    assert "skip_install_trust" not in text
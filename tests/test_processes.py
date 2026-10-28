import os

from helpers import make_settings

from sundocs.processes import build_specs


def test_specs(tmp_path):
    settings = make_settings(tmp_path, tmp_path)
    specs = {s.name: s for s in build_specs(settings)}
    assert list(specs) == ["caddy", "mint"]
    bin_dir = settings.project_dir / "bin"
    assert specs["caddy"].argv == [
        str(bin_dir / "caddy.exe"), "run", "--config", str(settings.data_dir / "Caddyfile"), "--adapter", "caddyfile",
    ]
    assert specs["caddy"].env == {"XDG_DATA_HOME": str(settings.data_dir)}
    assert specs["mint"].argv == [
        str(bin_dir / "mint" / "mint.cmd"), "dev", "--no-open", "--port", "19732", "--telemetry=false",
    ]
    assert specs["mint"].cwd == settings.publish_dir
    assert specs["mint"].env["PATH"].startswith(str(bin_dir / "node22") + os.pathsep)

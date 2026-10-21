from __future__ import annotations

import os
from pathlib import Path

from sundocs.supervisor import ProcessSpec


def caddy_exe(settings) -> Path:
    return settings.project_dir / "bin" / "caddy.exe"


def node_dir(settings) -> Path:
    return settings.project_dir / "bin" / "node22"


def mint_cmd(settings) -> Path:
    return settings.project_dir / "bin" / "mint" / "mint.cmd"


def build_specs(settings) -> list[ProcessSpec]:
    data = settings.data_dir
    return [
        ProcessSpec(
            "caddy",
            [str(caddy_exe(settings)), "run", "--config", str(data / "Caddyfile"), "--adapter", "caddyfile"],
            cwd=data,
            env={"XDG_DATA_HOME": str(data)},
        ),
        ProcessSpec(
            "mint",
            [str(mint_cmd(settings)), "dev", "--no-open", "--port", str(settings.mint_port), "--telemetry=false"],
            cwd=settings.publish_dir,
            env={"PATH": f"{node_dir(settings)}{os.pathsep}{os.environ.get('PATH', '')}"},
        ),
    ]

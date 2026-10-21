from pathlib import Path

from sundocs.config import Settings, load_settings


def make_settings(tmp_path: Path, repo_path: Path, **env: str) -> Settings:
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    values = {"SUNDOCS_REPO_PATH": str(repo_path), "SUNDOCS_LAN_HOST": "192.168.1.10", **env}
    return load_settings(project, environ=values)

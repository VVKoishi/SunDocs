import subprocess
from pathlib import Path

import pytest


class DocsRepo:
    def __init__(self, path: Path):
        self.path = path

    def git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(self.path), *args], check=True, capture_output=True, text=True
        )
        return proc.stdout.strip()

    def write(self, rel: str, text: str) -> None:
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def delete(self, rel: str) -> None:
        (self.path / rel).unlink()

    def commit(self, message: str = "update") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def docs_repo(tmp_path: Path) -> DocsRepo:
    path = tmp_path / "docs"
    path.mkdir()
    repo = DocsRepo(path)
    repo.git("init", "-q", "-b", "main")
    repo.git("config", "user.email", "test@example.com")
    repo.git("config", "user.name", "test")
    repo.git("config", "core.autocrlf", "false")
    return repo

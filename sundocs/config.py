from __future__ import annotations

import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


class ConfigError(ValueError):
    pass


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def detect_lan_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def _flag(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


_REASONING = {"off", "low", "medium", "high"}


def _reasoning(value: str, default: str) -> str:
    cleaned = value.strip().lower() or default
    if cleaned in {"none", "disabled", "false", "0"}:
        cleaned = "off"
    if cleaned not in _REASONING:
        allowed = "、".join(("off", "low", "medium", "high"))
        raise ConfigError(f"思考等级只能是 {allowed}，当前是 {value!r}")
    return cleaned


@dataclass(frozen=True)
class Settings:
    project_dir: Path
    repo_path: Path
    branch: str
    poll_interval: float | None
    site_port: int
    lan_host: str
    internal_port: int
    mint_port: int
    llm_api_base: str
    llm_api_key: str
    llm_model: str
    embedding_api_base: str
    embedding_api_key: str
    embedding_model: str
    embedding_blocks: bool
    rerank_enabled: bool
    rerank_api_base: str
    rerank_api_key: str
    rerank_model: str
    feishu_enabled: bool
    feishu_app_id: str
    feishu_app_secret: str
    feishu_root_node_token: str
    feishu_base_url: str
    llm_search_reasoning: str = "off"
    llm_assistant_reasoning: str = "high"

    @property
    def data_dir(self) -> Path:
        return self.project_dir / "data"

    @property
    def publish_dir(self) -> Path:
        return self.data_dir / "publish"

    @property
    def snapshot_dir(self) -> Path:
        return self.data_dir / "snapshot"

    @property
    def snapshot_rev_file(self) -> Path:
        return self.data_dir / "snapshot.rev"

    @property
    def state_file(self) -> Path:
        return self.data_dir / "state.json"

    @property
    def index_file(self) -> Path:
        return self.data_dir / "index.sqlite"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def chat_configured(self) -> bool:
        return bool(self.llm_api_base and self.llm_api_key and self.llm_model)

    @property
    def embedding_configured(self) -> bool:
        return bool(self.embedding_api_base and self.embedding_model)

    @property
    def rerank_configured(self) -> bool:
        return bool(self.rerank_enabled and self.rerank_api_base and self.rerank_model)


def load_settings(project_dir: Path, environ: Mapping[str, str] | None = None) -> Settings:
    project_dir = Path(project_dir).resolve()
    file_values = load_env_file(project_dir / "sundocs.env")
    env = os.environ if environ is None else environ

    def get(key: str, default: str = "") -> str:
        return env.get(key, file_values.get(key, default)).strip()

    repo = get("SUNDOCS_REPO_PATH")
    if not repo:
        raise ConfigError("sundocs.env 缺少 SUNDOCS_REPO_PATH（文档目录）")

    embedding_format = get("EMBEDDING_INPUT_FORMAT", "text").lower()
    if embedding_format not in ("text", "blocks"):
        raise ConfigError("sundocs.env 的 EMBEDDING_INPUT_FORMAT 只能是 text 或 blocks")
    embedding_blocks = embedding_format == "blocks"

    llm_base = get("LLM_API_BASE").rstrip("/")
    llm_key = get("LLM_API_KEY")
    raw_poll = get("SUNDOCS_POLL_INTERVAL_SECONDS")
    return Settings(
        project_dir=project_dir,
        repo_path=Path(repo),
        branch=get("SUNDOCS_BRANCH", "main"),
        poll_interval=float(raw_poll) if raw_poll else None,
        site_port=int(get("SUNDOCS_SITE_PORT", "80")),
        lan_host=get("SUNDOCS_LAN_HOST") or detect_lan_ip(),
        internal_port=int(get("SUNDOCS_INTERNAL_PORT", "19731")),
        mint_port=int(get("SUNDOCS_MINT_PORT", "19732")),
        llm_api_base=llm_base,
        llm_api_key=llm_key,
        llm_model=get("LLM_MODEL"),
        llm_search_reasoning=_reasoning(get("LLM_SEARCH_REASONING", "off"), "off"),
        llm_assistant_reasoning=_reasoning(get("LLM_ASSISTANT_REASONING", "high"), "high"),
        embedding_api_base=get("EMBEDDING_API_BASE").rstrip("/") or llm_base,
        embedding_api_key=get("EMBEDDING_API_KEY") or llm_key,
        embedding_model=get("EMBEDDING_MODEL"),
        embedding_blocks=embedding_blocks,
        rerank_enabled=_flag(get("RERANK_ENABLED", "false")),
        rerank_api_base=get("RERANK_API_BASE").rstrip("/") or llm_base,
        rerank_api_key=get("RERANK_API_KEY") or llm_key,
        rerank_model=get("RERANK_MODEL"),
        feishu_enabled=_flag(get("FEISHU_ENABLED", "false")),
        feishu_app_id=get("FEISHU_APP_ID"),
        feishu_app_secret=get("FEISHU_APP_SECRET"),
        feishu_root_node_token=get("FEISHU_ROOT_NODE_TOKEN"),
        feishu_base_url=get("FEISHU_BASE_URL", "https://open.feishu.cn").rstrip("/"),
    )

from pathlib import Path

import pytest

from sundocs.config import ConfigError, load_settings


def write_env(tmp_path: Path, text: str) -> None:
    (tmp_path / "sundocs.env").write_text(text, encoding="utf-8")


def test_defaults_and_fallbacks(tmp_path):
    write_env(
        tmp_path,
        "# 注释\n"
        "SUNDOCS_REPO_PATH=D:\\docs\n"
        "SUNDOCS_LAN_HOST=192.168.1.10\n"
        "LLM_API_BASE=http://llm.lan/v1/\n"
        "LLM_API_KEY=k\n"
        "LLM_MODEL=chat\n"
        "EMBEDDING_MODEL=emb\n"
        "RERANK_MODEL=rr\n",
    )
    s = load_settings(tmp_path, environ={})
    assert s.repo_path == Path("D:\\docs")
    assert s.branch == "main"
    assert s.poll_interval is None
    assert (s.site_port, s.internal_port, s.mint_port) == (80, 19731, 19732)
    assert s.llm_api_base == "http://llm.lan/v1"
    assert s.embedding_api_base == "http://llm.lan/v1"
    assert s.embedding_api_key == "k"
    assert s.rerank_api_base == "http://llm.lan/v1"
    assert s.rerank_enabled is False and s.rerank_configured is False
    assert s.feishu_enabled is False
    assert s.feishu_base_url == "https://open.feishu.cn"
    assert s.chat_configured and s.embedding_configured
    assert s.llm_search_reasoning == "off" and s.llm_assistant_reasoning == "high"
    assert s.data_dir == tmp_path.resolve() / "data"
    assert s.publish_dir == s.data_dir / "publish"
    assert s.state_file == s.data_dir / "state.json"
    assert s.index_file == s.data_dir / "index.sqlite"
    assert s.log_dir == s.data_dir / "logs"


def test_environ_overrides_file(tmp_path):
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\nSUNDOCS_BRANCH=main\n")
    s = load_settings(tmp_path, environ={"SUNDOCS_BRANCH": "release", "FEISHU_ENABLED": "true", "SUNDOCS_LAN_HOST": "10.0.0.2"})
    assert s.branch == "release"
    assert s.feishu_enabled is True
    assert s.lan_host == "10.0.0.2"


def test_unconfigured_models(tmp_path):
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\nSUNDOCS_LAN_HOST=10.0.0.2\n")
    s = load_settings(tmp_path, environ={})
    assert not s.chat_configured
    assert not s.embedding_configured
    assert not s.rerank_configured


def test_rerank_configured(tmp_path):
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\nSUNDOCS_LAN_HOST=10.0.0.2\nLLM_API_BASE=http://llm\nRERANK_ENABLED=true\nRERANK_MODEL=rr\n")
    s = load_settings(tmp_path, environ={})
    assert s.rerank_configured and s.rerank_api_base == "http://llm"


def test_missing_repo_path(tmp_path):
    write_env(tmp_path, "SUNDOCS_BRANCH=main\n")
    with pytest.raises(ConfigError, match="SUNDOCS_REPO_PATH"):
        load_settings(tmp_path, environ={})


def test_embedding_input_format(tmp_path):
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\n")
    assert load_settings(tmp_path, environ={}).embedding_blocks is False
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\nEMBEDDING_INPUT_FORMAT=blocks\n")
    assert load_settings(tmp_path, environ={}).embedding_blocks is True
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\nEMBEDDING_INPUT_FORMAT=text\n")
    assert load_settings(tmp_path, environ={}).embedding_blocks is False
    write_env(tmp_path, "SUNDOCS_REPO_PATH=D:\\docs\nEMBEDDING_INPUT_FORMAT=xml\n")
    with pytest.raises(ConfigError, match="EMBEDDING_INPUT_FORMAT"):
        load_settings(tmp_path, environ={})

from sundocs.state import FeishuNode, State, StateStore


def test_missing_file_gives_empty_state(tmp_path):
    state = StateStore(tmp_path / "state.json").load()
    assert state == State()


def test_roundtrip(tmp_path):
    store = StateStore(tmp_path / "data" / "state.json")
    state = State(
        published_revision="abc",
        synced_revision="abc",
        feishu_root="root",
        feishu_trash_token="trash",
        feishu={"guides/开始.mdx": FeishuNode("n1", "d1", "开始", None)},
    )
    store.save(state)
    assert store.load() == state
    assert not (tmp_path / "data" / "state.json.tmp").exists()
    assert "开始" in (tmp_path / "data" / "state.json").read_text(encoding="utf-8")

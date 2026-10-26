from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class FeishuNode:
    node_token: str
    obj_token: str
    title: str
    blob: str | None


@dataclass
class State:
    published_revision: str | None = None
    synced_revision: str | None = None
    feishu_root: str | None = None
    feishu_trash_token: str | None = None
    feishu_library_token: str | None = None
    feishu_library_title: str | None = None
    feishu_library_migrated: bool = False
    feishu: dict[str, FeishuNode] = field(default_factory=dict)


class StateStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> State:
        if not self.path.exists():
            return State()
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        return State(
            published_revision=raw.get("published_revision"),
            synced_revision=raw.get("synced_revision"),
            feishu_root=raw.get("feishu_root"),
            feishu_trash_token=raw.get("feishu_trash_token"),
            feishu_library_token=raw.get("feishu_library_token"),
            feishu_library_title=raw.get("feishu_library_title"),
            feishu_library_migrated=bool(raw.get("feishu_library_migrated")),
            feishu={k: FeishuNode(**v) for k, v in raw.get("feishu", {}).items()},
        )

    def save(self, state: State) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8")
        for attempt in range(20):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)

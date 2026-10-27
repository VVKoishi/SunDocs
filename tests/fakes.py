import zlib

from sundocs.feishu.client import FeishuError
from sundocs.llm import LLMError


class FakeEmbedder:
    def __init__(self, dim: int = 64):
        self.dim = dim
        self.calls: list[tuple[str, list[str]]] = []
        self.fail_on: str | None = None

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        texts = list(texts)
        if self.fail_on and any(self.fail_on in text for text in texts):
            raise LLMError(f"嵌入失败：{self.fail_on}")
        self.calls.append((model, texts))
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        lowered = text.lower()
        for i in range(len(lowered) - 1):
            vector[zlib.crc32(lowered[i : i + 2].encode("utf-8")) % self.dim] += 1.0
        return vector


class FakeReranker:
    def __init__(self):
        self.calls: list[tuple[str, str, list[str]]] = []
        self.fail = False

    def rerank(self, model: str, query: str, documents: list[str]) -> list[int]:
        if self.fail:
            raise LLMError("重排接口不可用")
        self.calls.append((model, query, list(documents)))
        return list(reversed(range(len(documents))))


class FakeFeishu:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.docs: dict[str, str] = {}
        self.calls: list[tuple] = []
        self.fail_titles: set[str] = set()
        self.create_attempts: list[str] = []
        self.deleted: set[str] = set()
        self.auth_error: FeishuError | None = None
        self._n = 0

    def authenticate(self) -> None:
        if self.auth_error:
            raise self.auth_error

    def get_node(self, token: str) -> dict:
        if token in self.deleted:
            raise FeishuError("api", 131005, f"node {token} not found")
        return {"space_id": "space", "title": "根", "node_token": token, "obj_token": "root-doc"}

    def delete_node(self, token: str) -> None:
        del self.nodes[token]
        self.deleted.add(token)

    def create_node(self, space_id: str, parent_token: str, title: str) -> dict:
        self.create_attempts.append(title)
        if title in self.fail_titles:
            raise FeishuError("api", 1, f"create {title} failed")
        self._n += 1
        token, obj = f"n{self._n}", f"d{self._n}"
        self.nodes[token] = {"parent": parent_token, "title": title, "obj": obj}
        self.docs[obj] = ""
        self.calls.append(("create", title))
        return {"node_token": token, "obj_token": obj}

    def update_title(self, space_id: str, node_token: str, title: str) -> None:
        if node_token in self.nodes:
            self.nodes[node_token]["title"] = title
            self.calls.append(("title", title))

    def move_node(self, space_id: str, node_token: str, target_parent_token: str) -> None:
        if target_parent_token in self.deleted:
            raise FeishuError("api", 131005, f"node {target_parent_token} not found")
        self.nodes[node_token]["parent"] = target_parent_token
        self.calls.append(("move", self.nodes[node_token]["title"]))

    def replace_document(self, document_id: str, markdown: str) -> None:
        self.docs[document_id] = markdown
        self.calls.append(("write", document_id))

    def children(self, parent_token: str) -> list[str]:
        return sorted(n["title"] for n in self.nodes.values() if n["parent"] == parent_token)

    def token_of(self, title: str) -> str:
        return next(t for t, n in self.nodes.items() if n["title"] == title)


class FakeChat:
    def __init__(self, pieces=("答案",), error: Exception | None = None):
        self.pieces = list(pieces)
        self.error = error
        self.calls: list[tuple[str, list[dict]]] = []
        self.event_calls: list[dict] = []
        self.rounds: list[list] = []

    def chat_stream(self, model: str, messages: list[dict]):
        self.calls.append((model, messages))
        yield from self.pieces
        if self.error:
            raise self.error

    def chat_events(self, model: str, messages: list[dict], tools: list[dict] | None = None, reasoning: str | None = None):
        """按脚本逐轮返回事件：rounds 的每一项是 [("text", 片段) | ("tool_calls", [...])]；用完后只返回 pieces 的文本。"""
        self.event_calls.append({"model": model, "messages": [dict(m) for m in messages], "tools": tools, "reasoning": reasoning})
        rounds = getattr(self, "rounds", None)
        if rounds:
            yield from rounds.pop(0)
        else:
            for piece in self.pieces:
                yield ("text", piece)
        if self.error:
            raise self.error

    def complete(self, model: str, messages: list[dict]) -> str:
        self.calls.append((model, messages))
        if self.error:
            raise self.error
        return "".join(self.pieces)

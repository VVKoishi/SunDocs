from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from sundocs.chunking import chunk_markdown
from sundocs.docset import DocSet, extract_title
from sundocs.llm import LLMError

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (path TEXT PRIMARY KEY, blob TEXT NOT NULL, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL,
    position INTEGER NOT NULL,
    heading TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB
);
CREATE INDEX IF NOT EXISTS chunks_by_path ON chunks(path, position);
"""
EMBED_BATCH = 10  # 常见的嵌入服务（如百炼 text-embedding-v4）单次最多 10 条
CANDIDATES = 20
RRF_K = 60
MAX_TERMS = 16
WORD = re.compile(r"[a-z0-9_]+")
CJK = re.compile(r"[\u3400-\u9fff]+")


def query_terms(query: str) -> list[str]:
    lowered = query.lower()
    terms = WORD.findall(lowered)
    for run in CJK.findall(lowered):
        if len(run) == 1:
            terms.append(run)
        else:
            terms.extend(run[i : i + 2] for i in range(len(run) - 1))
    return list(dict.fromkeys(terms))[:MAX_TERMS]


@dataclass(frozen=True)
class SearchHit:
    chunk_id: int
    path: str
    title: str
    heading: str
    text: str
    score: float | None = None  # 查询和该片段向量的余弦相关度；没有向量时为空


def _diverse(candidates: list[SearchHit], limit: int, per_document: int | None) -> list[SearchHit]:
    """同一篇文档只留前几条，同一小节只留最靠前的一条。"""
    if not per_document or per_document < 1:
        return candidates[:limit]
    picked: list[SearchHit] = []
    counts: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for hit in candidates:
        key = (hit.path, hit.heading)
        if key in seen or counts.get(hit.path, 0) >= per_document:
            continue
        picked.append(hit)
        seen.add(key)
        counts[hit.path] = counts.get(hit.path, 0) + 1
        if len(picked) >= limit:
            break
    return picked


@dataclass
class SearchResult:
    hits: list[SearchHit]
    mode: str
    reranked: bool = False
    warning: str | None = None


@dataclass
class IndexReport:
    indexed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.failed


def _embed_input(title: str, heading: str, text: str) -> str:
    return f"{title} / {heading}\n{text}" if heading else f"{title}\n{text}"


def _rrf(rankings: list[list[int]]) -> list[int]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))


class Index:
    def __init__(self, path: Path, embedder=None, embedding_model: str = "", reranker=None, rerank_model: str = ""):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._embedder = embedder
        self._embedding_model = embedding_model if embedder is not None else ""
        self._reranker = reranker
        self._rerank_model = rerank_model if reranker is not None else ""
        self._cache: tuple[list[SearchHit], list[int], np.ndarray | None] | None = None
        self._apply_model()

    @property
    def mode(self) -> str:
        return "hybrid" if self._embedding_model else "keyword"

    def close(self) -> None:
        self._conn.close()

    def _apply_model(self) -> None:
        with self._lock, self._conn:
            row = self._conn.execute("SELECT value FROM meta WHERE key = 'embedding_model'").fetchone()
            if row is not None and row[0] == self._embedding_model:
                return
            if row is not None:
                self._conn.execute("UPDATE documents SET blob = ''")
                self._conn.execute("UPDATE chunks SET embedding = NULL")
            self._conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('embedding_model', ?)", (self._embedding_model,)
            )
        self._cache = None

    def _embed(self, texts: list[str]) -> list[bytes | None]:
        if not self._embedding_model or not texts:
            return [None] * len(texts)
        out: list[bytes | None] = []
        for start in range(0, len(texts), EMBED_BATCH):
            vectors = self._embedder.embed(self._embedding_model, texts[start : start + EMBED_BATCH])
            out.extend(np.asarray(vector, dtype=np.float32).tobytes() for vector in vectors)
        return out

    def sync(self, docs: DocSet, read_blob: Callable[[str], bytes]) -> IndexReport:
        report = IndexReport()
        with self._lock:
            existing = dict(self._conn.execute("SELECT path, blob FROM documents").fetchall())
        for path in sorted(set(existing) - set(docs.docs)):
            with self._lock, self._conn:
                self._conn.execute("DELETE FROM chunks WHERE path = ?", (path,))
                self._conn.execute("DELETE FROM documents WHERE path = ?", (path,))
            self._cache = None
            report.removed.append(path)
        for path in sorted(docs.docs):
            blob = docs.docs[path]
            if existing.get(path) == blob:
                continue
            text = read_blob(blob).decode("utf-8", "replace")
            title = extract_title(text, path)
            chunks = chunk_markdown(text)
            try:
                vectors = self._embed([_embed_input(title, c.heading, c.text) for c in chunks])
            except LLMError as exc:
                report.failed[path] = str(exc)
                continue
            with self._lock, self._conn:
                self._conn.execute("DELETE FROM chunks WHERE path = ?", (path,))
                self._conn.executemany(
                    "INSERT INTO chunks(path, position, heading, text, embedding) VALUES (?, ?, ?, ?, ?)",
                    [(path, pos, c.heading, c.text, vec) for pos, (c, vec) in enumerate(zip(chunks, vectors))],
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO documents(path, blob, title) VALUES (?, ?, ?)", (path, blob, title)
                )
            self._cache = None
            report.indexed.append(path)
        return report

    def _snapshot(self) -> tuple[list[SearchHit], list[int], np.ndarray | None]:
        with self._lock:
            if self._cache is None:
                rows = self._conn.execute(
                    "SELECT c.id, c.path, d.title, c.heading, c.text, c.embedding "
                    "FROM chunks c JOIN documents d ON d.path = c.path ORDER BY c.id"
                ).fetchall()
                hits = [SearchHit(r[0], r[1], r[2], r[3], r[4]) for r in rows]
                embedded = [(r[0], np.frombuffer(r[5], dtype=np.float32)) for r in rows if r[5] is not None]
                ids: list[int] = []
                matrix = None
                if embedded:
                    dim = len(embedded[0][1])
                    embedded = [(cid, vec) for cid, vec in embedded if len(vec) == dim]
                    ids = [cid for cid, _ in embedded]
                    matrix = np.vstack([vec for _, vec in embedded])
                    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
                    matrix = matrix / np.where(norms == 0, 1, norms)
                self._cache = (hits, ids, matrix)
            return self._cache

    @staticmethod
    def _keyword(hits: list[SearchHit], query: str, count: int) -> list[int]:
        terms = query_terms(query)
        if not terms:
            return []
        scored: list[tuple[int, int]] = []
        for hit in hits:
            body = hit.text.lower()
            head = f"{hit.title} {hit.heading}".lower()
            score = sum(min(body.count(t), 5) for t in terms) + 3 * sum(1 for t in terms if t in head)
            if score:
                scored.append((-score, hit.chunk_id))
        scored.sort()
        return [chunk_id for _, chunk_id in scored[:count]]

    @staticmethod
    def _vector(ids: list[int], matrix: np.ndarray, query_vector: np.ndarray, count: int) -> tuple[list[int], dict[int, float]]:
        norm = np.linalg.norm(query_vector)
        scores = matrix @ (query_vector / norm if norm else query_vector)
        order = np.argsort(-scores, kind="stable")[:count]
        return [ids[int(i)] for i in order], {cid: float(scores[i]) for i, cid in enumerate(ids)}

    def search(self, query: str, limit: int = 8, keyword_only: bool = False, per_document: int | None = None) -> SearchResult:
        """keyword_only 时不调用远端向量与重排，只在已有关键词上排序。"""
        limit = max(1, min(int(limit), 50))
        count = max(CANDIDATES, limit)
        hits, ids, matrix = self._snapshot()
        by_id = {hit.chunk_id: hit for hit in hits}
        rankings = [self._keyword(hits, query, count)]
        mode = "keyword"
        warnings: list[str] = []
        vector_scores: dict[int, float] = {}
        use_vectors = bool(self._embedding_model) and not keyword_only
        if use_vectors and matrix is None:
            warnings.append("向量索引尚未建立，本次只用关键词检索")
        elif use_vectors:
            try:
                vector = np.asarray(self._embedder.embed(self._embedding_model, [query])[0], dtype=np.float32)
            except LLMError as exc:
                warnings.append(f"查询向量生成失败，已退回关键词检索：{exc}")
            else:
                if vector.shape[0] == matrix.shape[1]:
                    mode = "hybrid"
                    ranking, vector_scores = self._vector(ids, matrix, vector, count)
                    rankings.append(ranking)
                else:
                    warnings.append("查询向量维度与索引不一致，已退回关键词检索")
        candidates = []
        for chunk_id in _rrf(rankings)[:count]:
            hit = by_id[chunk_id]
            score = vector_scores.get(chunk_id)
            candidates.append(hit if score is None else SearchHit(hit.chunk_id, hit.path, hit.title, hit.heading, hit.text, round(score, 4)))
        reranked = False
        if candidates and self._rerank_model and not keyword_only:
            documents = [f"{hit.title}\n{hit.heading}\n{hit.text}" for hit in candidates]
            try:
                order = self._reranker.rerank(self._rerank_model, query, documents)
            except LLMError as exc:
                warnings.append(f"重排失败，保持融合顺序：{exc}")
            else:
                picked = [i for i in dict.fromkeys(order) if 0 <= i < len(candidates)]
                rest = [i for i in range(len(candidates)) if i not in set(picked)]
                candidates = [candidates[i] for i in picked + rest]
                reranked = True
        return SearchResult(_diverse(candidates, limit, per_document), mode, reranked, "；".join(warnings) or None)

    def list_documents(self, query: str = "", limit: int = 50) -> list[dict]:
        """已索引的文档（路径、标题），按路径排序；query 按空格拆成多个词，每个词都要出现在标题或路径里。"""
        terms = [t.casefold() for t in query.split() if t]
        with self._lock:
            rows = self._conn.execute("SELECT path, title FROM documents ORDER BY path COLLATE NOCASE").fetchall()
        matched = [
            {"path": path, "title": title}
            for path, title in rows
            if all(t in path.casefold() or t in title.casefold() for t in terms)
        ]
        return matched[: max(1, min(int(limit), 200))]

    def page_chunks(self, path: str, n: int) -> list[SearchHit]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT c.id, c.path, d.title, c.heading, c.text FROM chunks c "
                "JOIN documents d ON d.path = c.path WHERE c.path = ? ORDER BY c.position LIMIT ?",
                (path, n),
            ).fetchall()
        return [SearchHit(*row) for row in rows]

    def stats(self) -> dict:
        with self._lock:
            documents = self._conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            chunks, embedded = self._conn.execute("SELECT COUNT(*), COUNT(embedding) FROM chunks").fetchone()
        return {"documents": documents, "chunks": chunks, "embedded": embedded, "embedding_model": self._embedding_model}

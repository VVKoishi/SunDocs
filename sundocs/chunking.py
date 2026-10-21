from __future__ import annotations

import re
from dataclasses import dataclass

from sundocs.docset import FENCE, FRONTMATTER, normalize_text

HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")
JSX_TAG = re.compile(r"</?[A-Z][\w.]*(?:\s[^<>]*)?/?>")
MDX_ESM = re.compile(r"^\s*(import|export)\s")
BLANK_RUNS = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class Chunk:
    heading: str
    text: str


def _split(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    current = ""
    for para in text.split("\n\n"):
        candidate = f"{current}\n\n{para}" if current else para
        if current and len(candidate) > max_chars:
            parts.append(current)
            current = para
        else:
            current = candidate
    if current:
        parts.append(current)
    out: list[str] = []
    for part in parts:
        while len(part) > max_chars:
            out.append(part[:max_chars])
            part = part[max_chars:]
        if part:
            out.append(part)
    return out


def chunk_markdown(text: str, max_chars: int = 1200) -> list[Chunk]:
    body = FRONTMATTER.sub("", normalize_text(text), count=1)
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    heading = ""
    lines: list[str] = []
    in_fence = False

    def flush() -> None:
        content = BLANK_RUNS.sub("\n\n", "\n".join(lines)).strip()
        if content:
            sections.append((heading, content))

    for line in body.split("\n"):
        if FENCE.match(line):
            in_fence = not in_fence
            lines.append(line)
            continue
        if in_fence:
            lines.append(line)
            continue
        if MDX_ESM.match(line):
            continue
        match = HEADING.match(line)
        if match:
            flush()
            lines = []
            level = len(match.group(1))
            stack = [(lvl, title) for lvl, title in stack if lvl < level] + [(level, match.group(2))]
            heading = " > ".join(title for _, title in stack)
            continue
        lines.append(JSX_TAG.sub("", line))
    flush()
    return [Chunk(h, part) for h, content in sections for part in _split(content, max_chars)]

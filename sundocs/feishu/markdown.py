from __future__ import annotations

import re

from sundocs.docset import FENCE, FRONTMATTER, normalize_text

MDX_ESM = re.compile(r"^\s*(import|export)\s")
JSX_OPEN = re.compile(r"^\s*<([A-Z][\w.]*)(?=[\s>/]|$)")
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)[^)]*\)")
BACKTICK_RUN = re.compile(r"`+")


def _esm_end(lines: list[str], start: int) -> int:
    depth = 0
    for idx in range(start, len(lines)):
        line = lines[idx]
        if not line.strip():
            return idx - 1
        depth += sum(line.count(c) for c in "([{") - sum(line.count(c) for c in ")]}")
        if depth <= 0:
            return idx
    return len(lines) - 1


def _outer_fence(block: list[str]) -> str:
    longest = max((len(run) for line in block for run in BACKTICK_RUN.findall(line)), default=0)
    return "`" * max(3, longest + 1)


def _component_end(lines: list[str], start: int, name: str) -> int:
    escaped = re.escape(name)
    open_re = re.compile(rf"<{escaped}(?=[\s>/]|$)")
    close_re = re.compile(rf"</{escaped}\s*>")
    self_close_re = re.compile(rf"<{escaped}\b[^<>]*/>")
    first = lines[start]
    pending_tag = ">" not in first[first.index("<"):]
    depth = 0
    for idx in range(start, len(lines)):
        line = lines[idx]
        if pending_tag and idx > start:
            if line.rstrip().endswith("/>"):
                depth -= 1
                if depth <= 0:
                    return idx
                pending_tag = False
                continue
            if ">" in line:
                pending_tag = False
        opens = len(open_re.findall(line)) - len(self_close_re.findall(line))
        depth += opens - len(close_re.findall(line))
        if depth <= 0 and not pending_tag:
            return idx
    return len(lines) - 1


def to_feishu_markdown(text: str) -> str:
    text = FRONTMATTER.sub("", normalize_text(text), count=1)
    lines = text.split("\n")
    out: list[str] = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
            i += 1
            continue
        if in_fence:
            out.append(line)
            i += 1
            continue
        if MDX_ESM.match(line):
            i = _esm_end(lines, i) + 1
            continue
        match = JSX_OPEN.match(line)
        if match:
            end = _component_end(lines, i, match.group(1))
            block = lines[i : end + 1]
            fence = _outer_fence(block)
            out.append(f"{fence}mdx")
            out.extend(block)
            out.append(fence)
            i = end + 1
            continue
        out.append(IMAGE.sub(lambda m: f"[图片：{m.group(1) or m.group(2)}]({m.group(2)})", line))
        i += 1
    result = "\n".join(out).strip("\n")
    return f"{result}\n" if result.strip() else ""

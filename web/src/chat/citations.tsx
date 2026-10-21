import { useAuiState } from "@assistant-ui/react";
import type { FC } from "react";
import { mintlifyPrimary } from "../mintlify";
import { navigateInSite } from "./navigate";

export const CITE_PREFIX = "#sun-cite-";
// [1]、[1][2]、[1, 3]、[2，4]：回答里引用资料的写法
const PATTERN = /\[(\d{1,3}(?:\s*[,，、]\s*\d{1,3})*)\]/g;

type MdNode = { type: string; value?: string; url?: string; children?: MdNode[] };
const OPAQUE = new Set(["link", "linkReference", "definition", "code", "inlineCode", "html"]);

function split(value: string): MdNode[] | null {
  const out: MdNode[] = [];
  let last = 0;
  for (const match of value.matchAll(PATTERN)) {
    if (match.index > last) out.push({ type: "text", value: value.slice(last, match.index) });
    for (const n of match[1].split(/[,，、]/)) {
      const num = n.trim();
      out.push({ type: "link", url: `${CITE_PREFIX}${num}`, children: [{ type: "text", value: num }] });
    }
    last = match.index + match[0].length;
  }
  if (last === 0) return null;
  if (last < value.length) out.push({ type: "text", value: value.slice(last) });
  return out;
}

function transform(node: MdNode): void {
  if (!node.children || OPAQUE.has(node.type)) return;
  const next: MdNode[] = [];
  for (const child of node.children) {
    const replaced = child.type === "text" && child.value ? split(child.value) : null;
    if (replaced) next.push(...replaced);
    else {
      transform(child);
      next.push(child);
    }
  }
  node.children = next;
}

/** remark 插件：把回答正文里的 [n] 变成指向来源的引用链接（由 CitationLink 渲染成右上角角标）。 */
export function remarkCitations() {
  return (tree: MdNode) => transform(tree);
}

export type CitationSource = { id: string; url: string; title?: string; heading?: string };

/** 行内居中的小角标：悬浮显示来源标题，点击跳转到来源所在的小节。找不到对应来源时退回成普通文字。 */
export const CitationBadge: FC<{ n: number; source: CitationSource | undefined; onOpen: (source: CitationSource) => void }> = ({
  n,
  source,
  onOpen,
}) => {
  if (!source) return <>{`[${n}]`}</>;
  const label = source.title ?? source.url;
  const color = mintlifyPrimary();
  return (
    <sup className="aui-citation mx-px" style={{ fontSize: "1em", lineHeight: 0, verticalAlign: "middle" }}>
      <button
        type="button"
        title={label}
        aria-label={`来源 ${n}：${label}`}
        onClick={() => onOpen(source)}
        className="relative top-[0.3em] inline-flex h-[1.15em] min-w-[1.3em] cursor-pointer items-center justify-center rounded-[4px] px-[0.3em] text-[0.74em] leading-none font-semibold no-underline hover:underline"
        style={{ color, backgroundColor: `color-mix(in srgb, ${color} 14%, transparent)` }}
      >
        {n}
      </button>
    </sup>
  );
};

/** 在消息里渲染 [n]：从当前消息的来源列表里找到对应条目。 */
export const CitationLink: FC<{ n: number }> = ({ n }) => {
  const content = useAuiState((s) => s.message.content);
  const source = (content.filter((part) => part.type === "source") as CitationSource[]).find((part) => part.id === String(n));
  return <CitationBadge n={n} source={source} onOpen={(s) => navigateInSite(s.url, undefined, s.heading)} />;
};

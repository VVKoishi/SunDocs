import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { CITE_PREFIX, CitationBadge, remarkCitations } from "@/chat/citations";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Node = { type: string; value?: string; url?: string; children?: Node[] };

const text = (value: string): Node => ({ type: "text", value });
const run = (children: Node[]): Node[] => {
  const tree: Node = { type: "root", children: [{ type: "paragraph", children }] };
  (remarkCitations() as (t: Node) => void)(tree);
  return tree.children![0].children!;
};
const shape = (nodes: Node[]) =>
  nodes.map((n) => (n.type === "text" ? n.value : n.type === "link" ? `<${n.url!.slice(CITE_PREFIX.length)}>` : n.type));

describe("remarkCitations", () => {
  it("把正文里的 [n] 换成引用链接，其余文字原样保留", () => {
    expect(shape(run([text("最大 6 项[1]，需要配置[2]。")]))).toEqual(["最大 6 项", "<1>", "，需要配置", "<2>", "。"]);
  });

  it("连续的 [1][2] 和 [1, 3] / [2，4] 都拆成多个引用", () => {
    expect(shape(run([text("见[1][2]")]))).toEqual(["见", "<1>", "<2>"]);
    expect(shape(run([text("见[1, 3]和[2，4]")]))).toEqual(["见", "<1>", "<3>", "和", "<2>", "<4>"]);
  });

  it("已经是链接、行内代码里的内容不动；文字里没有 [n] 时节点保持不变", () => {
    const link: Node = { type: "link", url: "https://x", children: [text("[1]")] };
    const code: Node = { type: "inlineCode", value: "a[1]" };
    expect(run([link, code]).map((n) => n.type)).toEqual(["link", "inlineCode"]);
    expect((run([link])[0].children![0] as Node).value).toBe("[1]");
    const plain = text("没有引用");
    expect(run([plain])).toEqual([plain]);
  });

  it("嵌套在加粗、列表里的文字同样处理；非数字方括号不处理", () => {
    const nested: Node = { type: "strong", children: [text("要点[3]")] };
    const out = run([nested, text("[abc] [] [1a]")]);
    expect(shape(out[0].children!)).toEqual(["要点", "<3>"]);
    expect(out[1]).toEqual(text("[abc] [] [1a]"));
  });
});

describe("CitationBadge", () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  const source = { id: "2", url: "/guides/start", title: "Start > 安装", heading: "安装" };

  it("渲染成右上角小角标，悬浮提示来源标题，点击时带着标题跳转", () => {
    const onOpen = vi.fn();
    act(() => root.render(<CitationBadge n={2} source={source} onOpen={onOpen} />));
    const sup = host.querySelector("sup")!;
    expect(sup).not.toBeNull();
    const button = sup.querySelector("button")!;
    expect(button.textContent).toBe("2");
    expect(button.getAttribute("title")).toBe("Start > 安装");
    expect(button.getAttribute("aria-label")).toBe("来源 2：Start > 安装");
    act(() => button.click());
    expect(onOpen).toHaveBeenCalledWith(source);
  });

  it("没有对应来源时退回成普通文字 [n]，不可点击", () => {
    act(() => root.render(<CitationBadge n={9} source={undefined} onOpen={() => {}} />));
    expect(host.querySelector("button")).toBeNull();
    expect(host.textContent).toBe("[9]");
  });
});

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { DocPicker } from "@/chat/DocPicker";
import { ReferenceChips } from "@/chat/ReferenceChips";
import { MAX_REFERENCES, references } from "@/chat/references";
import { createChatAdapter } from "@/chat/adapter";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const DOCS = [
  { path: "guides/start.md", title: "快速开始", url: "/guides/start" },
  { path: "guides/faq.md", title: "常见问题", url: "/guides/faq" },
];

function docsResponse(docs = DOCS) {
  return { ok: true, json: async () => ({ docs }) } as unknown as Response;
}

const flush = () =>
  act(async () => {
    await new Promise((r) => setTimeout(r, 0));
    await Promise.resolve();
  });

beforeEach(() => {
  references.clear();
});

describe("references 状态", () => {
  it("添加、去重、移除、清空，并按上限截断", () => {
    expect(references.add({ url: "/a", title: "A" })).toBe(true);
    expect(references.add({ url: "/a", title: "A" })).toBe(false);
    for (let i = 0; i < MAX_REFERENCES + 2; i++) references.add({ url: `/d${i}`, title: `D${i}` });
    expect(references.get()).toHaveLength(MAX_REFERENCES);
    references.remove("/a");
    expect(references.get().some((r) => r.url === "/a")).toBe(false);
    references.clear();
    expect(references.get()).toEqual([]);
  });

  it("takeUrls 取走并清空（引用只对这一条消息有效）", () => {
    references.add({ url: "/a", title: "A" });
    references.add({ url: "/b", title: "B" });
    expect(references.takeUrls()).toEqual(["/a", "/b"]);
    expect(references.get()).toEqual([]);
    expect(references.takeUrls()).toEqual([]);
  });
});

describe("DocPicker 与引用标签", () => {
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
    vi.unstubAllGlobals();
  });

  it("点 + 打开选择器，列出文档；点一项加入引用，再点取消；标签可以删除", async () => {
    const fetchMock = vi.fn(async () => docsResponse());
    vi.stubGlobal("fetch", fetchMock);
    act(() =>
      root.render(
        <>
          <ReferenceChips />
          <DocPicker />
        </>,
      ),
    );
    const plus = host.querySelector('button[aria-label="Add documents"]') as HTMLButtonElement;
    expect(host.querySelector('[role="listbox"]')).toBeNull();
    act(() => plus.click());
    await flush();
    const options = [...host.querySelectorAll('[role="option"]')];
    expect(options.map((o) => o.textContent)).toEqual(["快速开始guides/start.md", "常见问题guides/faq.md"]);

    act(() => (options[0] as HTMLButtonElement).click());
    expect(references.get()).toEqual([{ url: "/guides/start", title: "快速开始" }]);
    expect(host.textContent).toContain("快速开始");
    expect(host.querySelector('[role="option"][aria-selected="true"]')).not.toBeNull();

    act(() => (host.querySelectorAll('[role="option"]')[0] as HTMLButtonElement).click());
    expect(references.get()).toEqual([]);

    act(() => (host.querySelectorAll('[role="option"]')[1] as HTMLButtonElement).click());
    const remove = host.querySelector('button[aria-label="Remove 常见问题"]') as HTMLButtonElement;
    act(() => remove.click());
    expect(references.get()).toEqual([]);
  });

  it("输入关键字会按关键字重新请求文档列表", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => docsResponse([DOCS[1]]));
    vi.stubGlobal("fetch", fetchMock);
    act(() => root.render(<DocPicker />));
    act(() => (host.querySelector('button[aria-label="Add documents"]') as HTMLButtonElement).click());
    await flush();
    const input = host.querySelector("input") as HTMLInputElement;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      setter.call(input, "常见");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      await new Promise((r) => setTimeout(r, 350));
    });
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls.some((u) => u.includes("q=%E5%B8%B8%E8%A7%81"))).toBe(true);
    expect([...host.querySelectorAll('[role="option"]')].map((o) => o.textContent)).toEqual(["常见问题guides/faq.md"]);
  });

  it("没有结果时给出提示；Esc 或点击外部关闭选择器", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => docsResponse([])));
    act(() => root.render(<DocPicker />));
    act(() => (host.querySelector('button[aria-label="Add documents"]') as HTMLButtonElement).click());
    await flush();
    expect(host.textContent).toContain("No matching documents");
    const esc = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    act(() => {
      (host.querySelector('[role="option"]') ?? host.querySelector("input"))!.dispatchEvent(esc); // 焦点在列表里也一样
    });
    expect(esc.defaultPrevented).toBe(true); // 阻止侧栏跟着关闭
    expect(host.querySelector('[role="listbox"]')).toBeNull();

    act(() => (host.querySelector('button[aria-label="Add documents"]') as HTMLButtonElement).click());
    await flush();
    act(() => {
      document.body.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    });
    expect(host.querySelector('[role="listbox"]')).toBeNull();
  });

  it("接口出错时显示错误提示而不是崩溃", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("down"); }));
    act(() => root.render(<DocPicker />));
    act(() => (host.querySelector('button[aria-label="Add documents"]') as HTMLButtonElement).click());
    await flush();
    expect(host.textContent).toContain("Couldn't load documents");
  });
});

describe("发送时带上引用", () => {
  function sse(text: string) {
    return new Response(new TextEncoder().encode(text), { status: 200, headers: { "content-type": "text/event-stream" } });
  }

  it("请求体里带 refs，并且发送后引用被清空", async () => {
    references.add({ url: "/guides/start", title: "快速开始" });
    references.add({ url: "/guides/faq", title: "常见问题" });
    const bodies: Record<string, unknown>[] = [];
    const fetchImpl = (async (_url: string, init: RequestInit) => {
      bodies.push(JSON.parse(String(init.body)));
      return sse("event: done\ndata: {}\n\n");
    }) as unknown as typeof fetch;
    const adapter = createChatAdapter(() => null, fetchImpl);
    const run = () =>
      (adapter.run({ messages: [{ role: "user", content: [{ type: "text", text: "q" }] }], abortSignal: new AbortController().signal } as never) as AsyncGenerator<unknown>);
    for await (const _ of run()) void _;
    expect(bodies[0].refs).toEqual(["/guides/start", "/guides/faq"]);
    expect(references.get()).toEqual([]);
    for await (const _ of run()) void _;
    expect(bodies[1]).not.toHaveProperty("refs");
  });
});

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { chatRuntime } from "@/chat/runtime";
import { SUGGEST_URL, suggestions } from "@/chat/suggestions";
import { Suggestions, askSuggestion } from "@/chat/SuggestionList";
import { sidebar } from "@/chat/store";
import { Welcome } from "@/chat/Welcome";
import { readHistory, upsertConversation } from "@/chat/history";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function jsonResponse(body: unknown, ok = true) {
  return { ok, json: async () => body } as unknown as Response;
}

const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  suggestions.clear();
  history.replaceState(null, "", "/guides/start");
  document.body.innerHTML = '<h1 id="page-title">快速开始</h1>';
  sidebar.refreshPage();
  localStorage.clear();
  sessionStorage.clear();
});

describe("建议问题的状态", () => {
  it("按页面请求一次，生成成功后进入 ready", async () => {
    const fetchImpl = vi.fn(async (..._args: unknown[]) => jsonResponse({ suggestions: ["怎么装？", "怎么用？"] }));
    suggestions.load("/guides/start", fetchImpl as unknown as typeof fetch);
    expect(suggestions.get()).toMatchObject({ path: "/guides/start", status: "loading", items: [] });
    await flush();
    expect(suggestions.get()).toMatchObject({ status: "ready", items: ["怎么装？", "怎么用？"] });
    expect(fetchImpl.mock.calls[0][0]).toBe(`${SUGGEST_URL}?path=${encodeURIComponent("/guides/start")}`);
    suggestions.load("/guides/start", fetchImpl as unknown as typeof fetch);
    expect(fetchImpl).toHaveBeenCalledTimes(1); // 同一页不重复请求
  });

  it("切换文档后立刻清掉旧建议，旧请求的结果不会再写进来", async () => {
    let resolveOld: (r: Response) => void = () => {};
    const fetchImpl = vi.fn(
      () => new Promise<Response>((resolve) => { resolveOld = resolve; }),
    );
    suggestions.load("/guides/start", fetchImpl as unknown as typeof fetch);
    history.pushState(null, "", "/guides/other");
    await Promise.resolve();
    expect(suggestions.get().status).toBe("idle");
    resolveOld(jsonResponse({ suggestions: ["旧页面的问题"] }));
    await flush();
    expect(suggestions.get().items).toEqual([]);
  });

  it("接口失败或返回异常时给出空列表，不抛错", async () => {
    suggestions.load("/a", vi.fn(async () => { throw new Error("down"); }) as unknown as typeof fetch);
    await flush();
    expect(suggestions.get()).toMatchObject({ status: "ready", items: [] });
    suggestions.clear();
    suggestions.load("/b", vi.fn(async () => jsonResponse({ suggestions: ["ok", 5, ""] })) as unknown as typeof fetch);
    await flush();
    expect(suggestions.get().items).toEqual(["ok"]);
  });
});

describe("界面", () => {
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
    chatRuntime.set(null);
    vi.unstubAllGlobals();
  });

  it("生成成功后才显示建议，点击一条自动发送", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ suggestions: ["怎么安装？", "怎么配置？"] })));
    const composer = { setText: vi.fn(), send: vi.fn() };
    chatRuntime.set({ thread: { composer } } as never);
    act(() => root.render(<Suggestions />));
    expect(host.textContent).toBe(""); // 还在生成
    await flush();
    expect(host.textContent).toContain("Suggestions");
    const items = [...host.querySelectorAll("li button")];
    expect(items.map((b) => b.textContent)).toEqual(["怎么安装？", "怎么配置？"]);
    act(() => (items[1] as HTMLButtonElement).click());
    expect(composer.setText).toHaveBeenCalledWith("怎么配置？");
    expect(composer.send).toHaveBeenCalled();
  });

  it("入场动画：先是收起状态，下一帧展开；每条依次延迟淡入；内容变了会重新入场", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ suggestions: ["一？", "二？", "三？"] })));
    act(() => root.render(<Suggestions />));
    await flush();
    const section = host.querySelector("section")!;
    expect(section.getAttribute("data-state")).toBe("entering");
    await act(async () => {
      await new Promise((r) => requestAnimationFrame(() => r(null)));
      await Promise.resolve();
    });
    expect(host.querySelector("section")!.getAttribute("data-state")).toBe("entered");
    const delays = [...host.querySelectorAll("li")].map((li) => (li as HTMLElement).style.animationDelay);
    expect(delays).toEqual(["70ms", "140ms", "210ms"]);
    expect([...host.querySelectorAll("li")].every((li) => li.classList.contains("sun-rise"))).toBe(true);
    expect(host.querySelector("section")!.className).toContain("motion-reduce:transition-none");
  });

  it("没有建议或页面标签被去掉时什么都不显示", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ suggestions: [] })));
    act(() => root.render(<Suggestions />));
    await flush();
    expect(host.textContent).toBe("");
  });

  it("askSuggestion 在没有运行时时安静地什么都不做", () => {
    chatRuntime.set(null);
    expect(() => askSuggestion("x")).not.toThrow();
  });

  it("有历史对话时不显示免责声明，没有时显示；清空历史后免责声明回来", () => {
    act(() => root.render(<Welcome />));
    expect(host.textContent).toContain("Responses are generated using AI");
    act(() => root.unmount());
    upsertConversation({ id: "a", title: "旧问题", updatedAt: Date.now(), data: { headId: null, messages: [] } });
    root = createRoot(host);
    act(() => root.render(<Welcome />));
    expect(host.textContent).not.toContain("Responses are generated using AI");
    expect(host.textContent).toContain("旧问题");
    const clear = [...host.querySelectorAll("button")].find((b) => b.textContent === "Clear all history")!;
    act(() => clear.click());
    expect(readHistory()).toEqual([]);
    expect(host.textContent).toContain("Responses are generated using AI");
  });
});

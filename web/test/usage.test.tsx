import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { UsageText, formatUsage, type Usage } from "@/chat/usage";
import { createChatAdapter } from "@/chat/adapter";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const full: Usage = { model: "deepseek-v4.1-flash", prompt_tokens: 2310, completion_tokens: 487, total_tokens: 2797, seconds: 6.34 };

describe("formatUsage", () => {
  it("模型、token（输入/输出）、耗时", () => {
    expect(formatUsage(full)).toBe("deepseek-v4.1-flash · 2,797 tokens (in 2,310 / out 487) · 6.3 s");
  });

  it("没有 token 数据时只显示模型和耗时；只有总数时不拆分", () => {
    expect(formatUsage({ model: "m", prompt_tokens: null, completion_tokens: null, total_tokens: null, seconds: 0.4 })).toBe("m · 0.4 s");
    expect(formatUsage({ model: "m", prompt_tokens: null, completion_tokens: null, total_tokens: 90, seconds: 12 })).toBe("m · 90 tokens · 12.0 s");
  });

  it("总数缺失时用输入加输出", () => {
    expect(formatUsage({ model: "m", prompt_tokens: 10, completion_tokens: 5, total_tokens: null, seconds: 1 })).toBe("m · 15 tokens (in 10 / out 5) · 1.0 s");
  });

  it("数据不完整或格式不对时不显示", () => {
    expect(formatUsage(undefined)).toBeNull();
    expect(formatUsage({} as Usage)).toBeNull();
    expect(formatUsage({ model: 5, seconds: "x" } as unknown as Usage)).toBeNull();
  });
});

describe("UsageText", () => {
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

  it("渲染成回答末尾的一行小字", () => {
    act(() => root.render(<UsageText usage={full} />));
    expect(host.textContent).toBe("deepseek-v4.1-flash · 2,797 tokens (in 2,310 / out 487) · 6.3 s");
    expect(host.firstElementChild!.className).toContain("text-xs");
  });

  it("没有用量时什么都不渲染", () => {
    act(() => root.render(<UsageText usage={undefined} />));
    expect(host.textContent).toBe("");
  });
});

describe("adapter 的 usage", () => {
  function sse(text: string) {
    return new Response(new TextEncoder().encode(text), { status: 200, headers: { "content-type": "text/event-stream" } });
  }

  async function lastResult(body: string) {
    const adapter = createChatAdapter(() => null, (async () => sse(body)) as unknown as typeof fetch);
    const results: Awaited<ReturnType<ReturnType<typeof createChatAdapter>["run"]> extends AsyncGenerator<infer T> ? T : never>[] = [];
    const runner = adapter.run({ messages: [{ role: "user", content: [{ type: "text", text: "q" }] }], abortSignal: new AbortController().signal } as never);
    for await (const result of runner as AsyncGenerator<never>) results.push(result);
    return results[results.length - 1] as { content: unknown[]; metadata?: { custom?: { usage?: Usage } } };
  }

  it("把 usage 事件放进消息的元数据，随对话一起保存", async () => {
    const body =
      'event: delta\ndata: {"text":"好"}\n\n' +
      `event: usage\ndata: ${JSON.stringify(full)}\n\n` +
      "event: done\ndata: {}\n\n";
    const result = await lastResult(body);
    expect(result.metadata?.custom?.usage).toEqual(full);
  });

  it("没有 usage 事件时不带元数据", async () => {
    const result = await lastResult('event: delta\ndata: {"text":"好"}\n\nevent: done\ndata: {}\n\n');
    expect(result.metadata).toBeUndefined();
  });
});

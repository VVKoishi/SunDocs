import type { ChatModelRunOptions, ThreadMessage } from "@assistant-ui/react";
import { createChatAdapter } from "@/chat/adapter";
import { streamOf } from "./sse.test";

function msg(role: "user" | "assistant", text: string, quote?: string): ThreadMessage {
  return {
    id: Math.random().toString(36),
    role,
    content: [{ type: "text", text }],
    metadata: { custom: quote ? { quote: { text: quote, messageId: "page" } } : {} },
  } as unknown as ThreadMessage;
}

function sseResponse(body: string): Response {
  return new Response(streamOf([body]), { status: 200, headers: { "content-type": "text/event-stream" } });
}

function options(messages: ThreadMessage[], abortSignal = new AbortController().signal) {
  return { messages, abortSignal } as unknown as ChatModelRunOptions;
}

async function runAll(adapter: ReturnType<typeof createChatAdapter>, opts: ChatModelRunOptions) {
  const results: any[] = [];
  const out = adapter.run(opts) as AsyncGenerator<any>;
  for await (const r of out) results.push(r);
  return results;
}

const SOURCES = 'event: sources\ndata: {"sources":[{"n":1,"title":"Start","heading":"安装","path":"guides/start.md","url":"/guides/start"}],"warning":null}\n\n';

it("请求体带 page、quote、history", async () => {
  const fetchImpl = vi.fn(async () => sseResponse("event: done\ndata: {}\n\n"));
  const adapter = createChatAdapter(() => "/guides/start", fetchImpl as unknown as typeof fetch);
  await runAll(adapter, options([msg("user", "q1"), msg("assistant", "a1"), msg("user", "q2", "选中")]));
  const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toBe("/sun/chat/api");
  expect(init.method).toBe("POST");
  expect(JSON.parse(init.body as string)).toEqual({
    question: "q2",
    history: [
      { role: "user", content: "q1" },
      { role: "assistant", content: "a1" },
    ],
    page: "/guides/start",
    quote: "选中",
  });
});

it("getPage 返回 null 时不带 page", async () => {
  const fetchImpl = vi.fn(async () => sseResponse("event: done\ndata: {}\n\n"));
  await runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")]));
  const body = JSON.parse((fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
  expect(body).not.toHaveProperty("page");
  expect(body).not.toHaveProperty("quote");
});

it("delta 累加并附带来源", async () => {
  const fetchImpl = vi.fn(async () =>
    sseResponse(SOURCES + 'event: delta\ndata: {"text":"你"}\n\nevent: delta\ndata: {"text":"好"}\n\nevent: done\ndata: {}\n\n'),
  );
  const results = await runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")]));
  const last = results[results.length - 1];
  expect(last.content[0]).toEqual({ type: "text", text: "你好" });
  expect(last.content[1]).toEqual({
    type: "source", sourceType: "url", id: "1", url: "/guides/start", title: "Start > 安装", heading: "安装",
  });
});

it("来源里的标题取最后一级，用于跳转后定位锚点", async () => {
  const nested =
    'event: sources\ndata: {"sources":[{"n":1,"title":"Spec","heading":"手册 V8 > 3. 三种模式 > 模式 C：离线模式","url":"/s"},{"n":2,"title":"No heading","heading":"","url":"/t"}]}\n\n';
  const fetchImpl = vi.fn(async () => sseResponse(nested + "event: done\ndata: {}\n\n"));
  const results = await runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")]));
  const parts = results[results.length - 1].content;
  expect(parts[1]).toMatchObject({ heading: "模式 C：离线模式" });
  expect(parts[2]).not.toHaveProperty("heading");
});

it("503 JSON 抛出后端 error 文案", async () => {
  const fetchImpl = vi.fn(
    async () =>
      new Response(JSON.stringify({ error: "问答未配置：sundocs.env 缺少 LLM_API_KEY" }), {
        status: 503,
        headers: { "content-type": "application/json" },
      }),
  );
  await expect(runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")]))).rejects.toThrow(
    "问答未配置：sundocs.env 缺少 LLM_API_KEY",
  );
});

it("非 JSON 的错误响应给出 HTTP 状态", async () => {
  const fetchImpl = vi.fn(async () => new Response("bad gateway", { status: 502 }));
  await expect(runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")]))).rejects.toThrow(
    "Request failed (HTTP 502)",
  );
});

it("SSE error 事件抛出", async () => {
  const fetchImpl = vi.fn(async () => sseResponse('event: delta\ndata: {"text":"半"}\n\nevent: error\ndata: {"message":"对话接口返回 401"}\n\n'));
  await expect(runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")]))).rejects.toThrow(
    "对话接口返回 401",
  );
});

it("透传 abortSignal", async () => {
  const controller = new AbortController();
  const fetchImpl = vi.fn(async () => sseResponse("event: done\ndata: {}\n\n"));
  await runAll(createChatAdapter(() => null, fetchImpl as unknown as typeof fetch), options([msg("user", "q")], controller.signal));
  expect((fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1].signal).toBe(controller.signal);
});

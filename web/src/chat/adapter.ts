import type { ChatModelAdapter, ThreadMessage } from "@assistant-ui/react";
import { references } from "./references";
import { parseSSE } from "./sse";
import type { Usage } from "./usage";

export const CHAT_API = "/sun/chat/api";

type Source = { n: number; title: string; heading: string; url: string };

function messageText(message: ThreadMessage): string {
  return message.content.map((part) => (part.type === "text" ? part.text : "")).join("");
}

function messageQuote(message: ThreadMessage): string | undefined {
  const custom = message.metadata?.custom as { quote?: { text?: unknown } } | undefined;
  return typeof custom?.quote?.text === "string" ? custom.quote.text : undefined;
}

/** 标题路径里最后一级，就是来源片段所在的小节，跳转后要定位到它。 */
export function leafHeading(path: string): string {
  return path.split(" > ").pop()?.trim() ?? "";
}

function toSourcePart(source: Source) {
  const heading = source.heading ? leafHeading(source.heading) : "";
  return {
    type: "source" as const,
    sourceType: "url" as const,
    id: String(source.n),
    url: source.url,
    title: source.heading ? `${source.title} > ${source.heading}` : source.title,
    ...(heading ? { heading } : {}),
  };
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.error === "string") return body.error;
  } catch {
    // 不是 JSON 时退回到 HTTP 状态
  }
  return `Request failed (HTTP ${response.status})`;
}

export function createChatAdapter(
  getPage: () => string | null,
  fetchImpl: typeof fetch = (...args) => fetch(...args),
): ChatModelAdapter {
  return {
    async *run({ messages, abortSignal }) {
      const last = messages[messages.length - 1];
      const history = messages
        .slice(0, -1)
        .filter((m) => m.role === "user" || m.role === "assistant")
        .map((m) => ({ role: m.role, content: messageText(m) }))
        .filter((m) => m.content);
      const body: Record<string, unknown> = { question: messageText(last), history };
      const page = getPage();
      if (page) body.page = page;
      const quote = messageQuote(last);
      if (quote) body.quote = quote;
      const refs = references.takeUrls(); // 用 + 引用的文档：只对这条消息有效
      if (refs.length) body.refs = refs;

      const response = await fetchImpl(CHAT_API, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
        signal: abortSignal,
      });
      if (!response.ok || !response.body || !(response.headers.get("content-type") ?? "").includes("text/event-stream")) {
        throw new Error(await errorMessage(response));
      }

      let text = "";
      let sources: ReturnType<typeof toSourcePart>[] = [];
      let usage: Usage | undefined;
      const result = () => ({
        content: [{ type: "text" as const, text }, ...sources],
        ...(usage ? { metadata: { custom: { usage } } } : {}),
      });
      for await (const { event, data } of parseSSE(response.body)) {
        if (event === "sources") {
          sources = (data.sources ?? []).map(toSourcePart);
        } else if (event === "delta") {
          text += data.text ?? "";
          yield result();
        } else if (event === "usage") {
          usage = data as Usage;
        } else if (event === "error") {
          throw new Error(data.message ?? "Something went wrong");
        } else if (event === "done") {
          break;
        }
      }
      yield result();
    },
  };
}

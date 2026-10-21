import { parseSSE } from "@/chat/sse";

export function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect<T>(gen: AsyncGenerator<T>): Promise<T[]> {
  const out: T[] = [];
  for await (const item of gen) out.push(item);
  return out;
}

it("解析跨 chunk 的事件", async () => {
  const events = await collect(parseSSE(streamOf(['event: delta\ndata: {"te', 'xt":"你"}\n\nevent: done\ndata: {}\n\n'])));
  expect(events).toEqual([
    { event: "delta", data: { text: "你" } },
    { event: "done", data: {} },
  ]);
});

it("一个 chunk 里有多条事件，且支持 CRLF", async () => {
  const events = await collect(
    parseSSE(streamOf(['event: delta\r\ndata: {"text":"a"}\r\n\r\nevent: delta\ndata: {"text":"b"}\n\n'])),
  );
  expect(events.map((e) => e.data.text)).toEqual(["a", "b"]);
});

it("流结束时没有空行也能吐出最后一条事件", async () => {
  const events = await collect(parseSSE(streamOf(['event: done\ndata: {}'])));
  expect(events).toEqual([{ event: "done", data: {} }]);
});

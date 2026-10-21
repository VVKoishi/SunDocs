import {
  CURRENT_KEY,
  HISTORY_KEY,
  MAX_CONVERSATIONS,
  clearHistory,
  conversationTitle,
  formatTime,
  readHistory,
  removeConversation,
  upsertConversation,
  type Conversation,
} from "@/chat/history";

function repo(question: string, answer = "回答"): Conversation["data"] {
  return {
    headId: "a1",
    messages: [
      { parentId: null, message: { id: "u1", role: "user", content: [{ type: "text", text: question }], attachments: [], metadata: { custom: {} }, createdAt: new Date(0) } },
      { parentId: "u1", message: { id: "a1", role: "assistant", content: [{ type: "text", text: answer }], metadata: { custom: {} }, createdAt: new Date(0), status: { type: "complete", reason: "stop" } } },
    ],
  } as unknown as Conversation["data"];
}

function conv(id: string, updatedAt: number, question = `问题 ${id}`): Conversation {
  return { id, title: question, updatedAt, data: repo(question) };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

it("标题取第一个用户问题，过长时截断，空对话没有标题", () => {
  expect(conversationTitle(repo("怎么调整容量？"))).toBe("怎么调整容量？");
  expect(conversationTitle(repo("很长的问题".repeat(20)))).toBe("很长的问题".repeat(20).slice(0, 40) + "…");
  expect(conversationTitle({ headId: null, messages: [] })).toBe("");
});

it("保存后按最近更新时间倒序读取", () => {
  upsertConversation(conv("a", 100));
  upsertConversation(conv("b", 300));
  upsertConversation(conv("c", 200));
  expect(readHistory().map((c) => c.id)).toEqual(["b", "c", "a"]);
});

it("同一个 id 再次保存是更新，不是新增", () => {
  upsertConversation(conv("a", 100, "旧问题"));
  upsertConversation({ ...conv("a", 500, "旧问题"), title: "新标题" });
  const all = readHistory();
  expect(all).toHaveLength(1);
  expect(all[0]).toMatchObject({ id: "a", title: "新标题", updatedAt: 500 });
});

it("消息里的日期在读取后仍是 Date", () => {
  upsertConversation(conv("a", 1));
  const first = readHistory()[0].data.messages[0].message as { createdAt: unknown };
  expect(first.createdAt).toBeInstanceOf(Date);
});

it("超过上限时丢掉最旧的", () => {
  for (let i = 0; i < MAX_CONVERSATIONS + 5; i++) upsertConversation(conv(`c${i}`, i));
  const all = readHistory();
  expect(all).toHaveLength(MAX_CONVERSATIONS);
  expect(all[0].id).toBe(`c${MAX_CONVERSATIONS + 4}`);
  expect(all.some((c) => c.id === "c0")).toBe(false);
});

it("删除单条和清空", () => {
  upsertConversation(conv("a", 1));
  upsertConversation(conv("b", 2));
  removeConversation("a");
  expect(readHistory().map((c) => c.id)).toEqual(["b"]);
  clearHistory();
  expect(readHistory()).toEqual([]);
  expect(localStorage.getItem(HISTORY_KEY)).toBeNull();
});

it("存储损坏或结构不对时当作没有历史", () => {
  localStorage.setItem(HISTORY_KEY, "{坏的");
  expect(readHistory()).toEqual([]);
  localStorage.setItem(HISTORY_KEY, JSON.stringify([{ id: 1 }, null, { id: "ok", title: "t", updatedAt: 1, data: { headId: null, messages: [] } }]));
  expect(readHistory().map((c) => c.id)).toEqual(["ok"]);
});

it("存储写满时丢掉最旧的几条后重试，仍写不进去就放弃而不是抛错", () => {
  upsertConversation(conv("old", 1));
  upsertConversation(conv("mid", 2));
  const real = Storage.prototype.setItem;
  let first = true;
  const spy2 = vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
    if (first) {
      first = false;
      throw new DOMException("full", "QuotaExceededError");
    }
    real.call(this, key, value);
  });
  expect(() => upsertConversation(conv("new", 3))).not.toThrow();
  spy2.mockRestore();
  expect(readHistory().some((c) => c.id === "new")).toBe(true);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("full", "QuotaExceededError");
  });
  expect(() => upsertConversation(conv("x", 4))).not.toThrow();
  vi.restoreAllMocks();
});

it("相对时间显示", () => {
  const now = new Date(2026, 9, 21, 12, 0, 0).getTime();
  expect(formatTime(now - 20_000, now)).toBe("Just now");
  expect(formatTime(now - 5 * 60_000, now)).toBe("5 min ago");
  expect(formatTime(new Date(2026, 9, 21, 8, 5).getTime(), now)).toBe("Today 08:05");
  expect(formatTime(new Date(2026, 9, 20, 23, 30).getTime(), now)).toBe("Yesterday 23:30");
  expect(formatTime(new Date(2026, 9, 10, 9, 0).getTime(), now)).toBe("10-10 09:00");
  expect(formatTime(new Date(2025, 11, 31, 9, 0).getTime(), now)).toBe("2025-12-31");
});

it("CURRENT_KEY 是会话级的当前对话标记", () => {
  expect(CURRENT_KEY).toBe("sundocs.conversationId");
});

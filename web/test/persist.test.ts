import type { AssistantRuntime } from "@assistant-ui/react";
import { CURRENT_KEY, readHistory } from "@/chat/history";
import { THREAD_KEY, clearThread, loadConversation, saveThread, startNewChat } from "@/chat/persist";

function userMessage(text: string) {
  return {
    parentId: null,
    message: { id: "u", role: "user", content: [{ type: "text", text }], attachments: [], metadata: { custom: {} }, createdAt: new Date(1) },
  };
}

function fakeRuntime(question: string | null) {
  const data = { headId: question ? "u" : null, messages: question ? [userMessage(question)] : [] };
  const thread = {
    export: vi.fn(() => data),
    import: vi.fn(),
    reset: vi.fn(),
    cancelRun: vi.fn(),
    getState: vi.fn(() => ({ isRunning: false })),
    subscribe: vi.fn(),
  };
  return { runtime: { thread } as unknown as AssistantRuntime, thread, data };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

it("保存当前对话：写入当前标签页，同时进入历史记录", () => {
  const { runtime } = fakeRuntime("怎么调整容量？");
  saveThread(runtime);
  expect(sessionStorage.getItem(THREAD_KEY)).toContain("怎么调整容量？");
  const history = readHistory();
  expect(history).toHaveLength(1);
  expect(history[0].title).toBe("怎么调整容量？");
  expect(sessionStorage.getItem(CURRENT_KEY)).toBe(history[0].id);
});

it("同一个对话继续提问只更新同一条历史", () => {
  saveThread(fakeRuntime("第一个问题").runtime);
  saveThread(fakeRuntime("第一个问题").runtime);
  expect(readHistory()).toHaveLength(1);
});

it("还没有提问的空对话不进历史", () => {
  saveThread(fakeRuntime(null).runtime);
  expect(readHistory()).toEqual([]);
});

it("新对话之后再提问是另一条历史", () => {
  const first = fakeRuntime("问题一");
  saveThread(first.runtime);
  clearThread(first.runtime);
  expect(first.thread.reset).toHaveBeenCalled();
  expect(sessionStorage.getItem(THREAD_KEY)).toBeNull();
  expect(sessionStorage.getItem(CURRENT_KEY)).toBeNull();
  saveThread(fakeRuntime("问题二").runtime);
  expect(readHistory().map((c) => c.title).sort()).toEqual(["问题一", "问题二"]);
});

it("从历史里恢复一条对话：取消进行中的回答、载入内容，之后的提问继续写回这一条", () => {
  saveThread(fakeRuntime("老问题").runtime);
  const saved = readHistory()[0];
  const { runtime, thread } = fakeRuntime("当前问题");
  thread.getState.mockReturnValue({ isRunning: true });
  loadConversation(runtime, saved);
  expect(thread.cancelRun).toHaveBeenCalled();
  expect(thread.reset).toHaveBeenCalled();
  expect(thread.import).toHaveBeenCalledWith(saved.data);
  expect(sessionStorage.getItem(CURRENT_KEY)).toBe(saved.id);

  saveThread(fakeRuntime("老问题").runtime);
  expect(readHistory()).toHaveLength(1);
});

it("开始新对话：当前对话先存进历史，再清空；正在回答的先停掉", () => {
  const { runtime, thread } = fakeRuntime("还没存过的问题");
  thread.getState.mockReturnValue({ isRunning: true });
  startNewChat(runtime);
  expect(thread.cancelRun).toHaveBeenCalled();
  expect(thread.reset).toHaveBeenCalled();
  expect(readHistory().map((c) => c.title)).toEqual(["还没存过的问题"]);
  expect(sessionStorage.getItem(THREAD_KEY)).toBeNull();
  expect(sessionStorage.getItem(CURRENT_KEY)).toBeNull();
});

it("空对话点开始新对话不会产生历史记录", () => {
  startNewChat(fakeRuntime(null).runtime);
  expect(readHistory()).toEqual([]);
});

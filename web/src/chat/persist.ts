import type { AssistantRuntime, ExportedMessageRepository } from "@assistant-ui/react";
import { references } from "./references";
import { CURRENT_KEY, conversationTitle, newConversationId, upsertConversation, type Conversation } from "./history";

export const THREAD_KEY = "sundocs.thread";

function revive(key: string, value: unknown) {
  return key === "createdAt" && typeof value === "string" ? new Date(value) : value;
}

export function restoreThread(runtime: AssistantRuntime): void {
  try {
    const raw = sessionStorage.getItem(THREAD_KEY);
    if (!raw) return;
    runtime.thread.import(JSON.parse(raw, revive) as ExportedMessageRepository);
  } catch {
    sessionStorage.removeItem(THREAD_KEY);
  }
}

export function persistThread(runtime: AssistantRuntime): () => void {
  let wasRunning = false;
  return runtime.thread.subscribe(() => {
    const running = runtime.thread.getState().isRunning;
    if (wasRunning && !running) saveThread(runtime);
    wasRunning = running;
  });
}

/** 当前对话存两份：当前标签页里一份（刷新后恢复），历史记录里一份（localStorage，随时可以翻出来）。 */
export function saveThread(runtime: AssistantRuntime): void {
  try {
    const data = runtime.thread.export();
    sessionStorage.setItem(THREAD_KEY, JSON.stringify(data));
    const title = conversationTitle(data);
    if (!title) return;
    let id = sessionStorage.getItem(CURRENT_KEY);
    if (!id) {
      id = newConversationId();
      sessionStorage.setItem(CURRENT_KEY, id);
    }
    upsertConversation({ id, title, updatedAt: Date.now(), data });
  } catch {
    // 存储满或不可用时放弃持久化
  }
}

/** "新对话"：清空当前对话；已经在历史里的那条保留。 */
export function clearThread(runtime: AssistantRuntime): void {
  sessionStorage.removeItem(THREAD_KEY);
  sessionStorage.removeItem(CURRENT_KEY);
  runtime.thread.reset();
}

/** "新对话"和"历史"共用的入口：先把当前对话存进历史（正在回答的先停掉），再回到带历史列表的新对话页。 */
export function startNewChat(runtime: AssistantRuntime): void {
  references.clear();
  if (runtime.thread.getState().isRunning) runtime.thread.cancelRun();
  saveThread(runtime);
  clearThread(runtime);
}

/** 切换到历史里的某条对话；之后继续提问会写回这一条。 */
export function loadConversation(runtime: AssistantRuntime, conversation: Conversation): void {
  if (runtime.thread.getState().isRunning) runtime.thread.cancelRun();
  runtime.thread.reset();
  runtime.thread.import(conversation.data);
  try {
    sessionStorage.setItem(THREAD_KEY, JSON.stringify(conversation.data));
    sessionStorage.setItem(CURRENT_KEY, conversation.id);
  } catch {
    // 忽略
  }
}

import type { ExportedMessageRepository } from "@assistant-ui/react";

export const HISTORY_KEY = "sundocs.history";
/** 当前标签页正在进行的对话 id（会话级）；历史本身存在 localStorage，关掉浏览器也在。 */
export const CURRENT_KEY = "sundocs.conversationId";
export const MAX_CONVERSATIONS = 50;
const TITLE_MAX = 40;

export type Conversation = { id: string; title: string; updatedAt: number; data: ExportedMessageRepository };

function revive(key: string, value: unknown) {
  return key === "createdAt" && typeof value === "string" ? new Date(value) : value;
}

function isConversation(value: unknown): value is Conversation {
  if (!value || typeof value !== "object") return false;
  const c = value as Partial<Conversation>;
  return (
    typeof c.id === "string" &&
    typeof c.title === "string" &&
    typeof c.updatedAt === "number" &&
    !!c.data &&
    Array.isArray((c.data as { messages?: unknown }).messages)
  );
}

export function readHistory(): Conversation[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw, revive);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isConversation).sort((a, b) => b.updatedAt - a.updatedAt);
  } catch {
    return [];
  }
}

function writeHistory(list: Conversation[]): void {
  const items = [...list];
  for (;;) {
    try {
      if (items.length === 0) localStorage.removeItem(HISTORY_KEY);
      else localStorage.setItem(HISTORY_KEY, JSON.stringify(items));
      return;
    } catch {
      // 存储写满：丢掉最旧的一条再试；一条都放不下就放弃，不影响当前对话
      if (items.length === 0) return;
      items.pop();
    }
  }
}

export function upsertConversation(conversation: Conversation): void {
  const others = readHistory().filter((c) => c.id !== conversation.id);
  const list = [conversation, ...others].sort((a, b) => b.updatedAt - a.updatedAt).slice(0, MAX_CONVERSATIONS);
  writeHistory(list);
}

export function removeConversation(id: string): void {
  writeHistory(readHistory().filter((c) => c.id !== id));
}

export function clearHistory(): void {
  writeHistory([]);
}

export function newConversationId(): string {
  return `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

/** 第一个用户问题作为标题；还没有提问时返回空串（空对话不进历史）。 */
export function conversationTitle(repo: ExportedMessageRepository): string {
  for (const { message } of repo.messages) {
    if (message.role !== "user") continue;
    const text = message.content
      .map((part) => (part.type === "text" ? part.text : ""))
      .join(" ")
      .replace(/\s+/g, " ")
      .trim();
    if (!text) continue;
    return text.length > TITLE_MAX ? `${text.slice(0, TITLE_MAX)}…` : text;
  }
  return "";
}

const pad = (n: number) => String(n).padStart(2, "0");

export function formatTime(timestamp: number, now: number = Date.now()): string {
  const diff = now - timestamp;
  if (diff < 60_000) return "Just now";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} min ago`;
  const t = new Date(timestamp);
  const n = new Date(now);
  const clock = `${pad(t.getHours())}:${pad(t.getMinutes())}`;
  const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOfDay(n) - startOfDay(t)) / 86_400_000);
  if (days === 0) return `Today ${clock}`;
  if (days === 1) return `Yesterday ${clock}`;
  if (t.getFullYear() === n.getFullYear()) return `${pad(t.getMonth() + 1)}-${pad(t.getDate())} ${clock}`;
  return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`;
}

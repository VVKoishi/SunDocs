import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { HistoryList } from "@/chat/HistoryPanel";
import { CURRENT_KEY, readHistory, upsertConversation, type Conversation } from "@/chat/history";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function conv(id: string, title: string, updatedAt: number): Conversation {
  return { id, title, updatedAt, data: { headId: null, messages: [] } };
}

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

it("没有历史时什么都不显示", () => {
  act(() => root.render(<HistoryList onSelect={() => {}} />));
  expect(host.textContent).toBe("");
});

it("按最近更新倒序列出，点击一条把它交给 onSelect", () => {
  upsertConversation(conv("a", "旧问题", Date.now() - 3_600_000 * 5));
  upsertConversation(conv("b", "新问题", Date.now() - 10_000));
  const onSelect = vi.fn();
  act(() => root.render(<HistoryList onSelect={onSelect} />));
  expect(host.textContent).toContain("History");
  const titles = [...host.querySelectorAll("li > button:first-child")].map((b) => b.getAttribute("title"));
  expect(titles).toEqual(["新问题", "旧问题"]);
  act(() => (host.querySelector("li > button:first-child") as HTMLButtonElement).click());
  expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: "b" }));
});

it("当前对话高亮；删除一条后列表更新并写回存储", () => {
  upsertConversation(conv("a", "问题 A", 2));
  upsertConversation(conv("b", "问题 B", 1));
  sessionStorage.setItem(CURRENT_KEY, "a");
  act(() => root.render(<HistoryList onSelect={() => {}} />));
  expect(host.querySelector("li > button:first-child")!.className).toContain("bg-accent");
  act(() => (host.querySelector('button[aria-label="Delete this conversation"]') as HTMLButtonElement).click());
  expect(readHistory().map((c) => c.id)).toEqual(["b"]);
  expect(host.querySelectorAll("li")).toHaveLength(1);
});

it("清空全部后整块消失", () => {
  upsertConversation(conv("a", "问题 A", 2));
  act(() => root.render(<HistoryList onSelect={() => {}} />));
  const clear = [...host.querySelectorAll("button")].find((b) => b.textContent === "Clear all history")!;
  act(() => clear.click());
  expect(readHistory()).toEqual([]);
  expect(host.textContent).toBe("");
});

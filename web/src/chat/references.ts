export type Reference = { url: string; title: string };

export const MAX_REFERENCES = 5;

let items: Reference[] = [];
const listeners = new Set<() => void>();

function set(next: Reference[]) {
  items = next;
  for (const listener of listeners) listener();
}

/** 用户在输入框里用 + 特意引用的文档（不限于当前页面）：只对下一条消息有效，发送后清空。 */
export const references = {
  get: () => items,
  subscribe(cb: () => void) {
    listeners.add(cb);
    return () => listeners.delete(cb);
  },
  add(ref: Reference): boolean {
    if (items.length >= MAX_REFERENCES || items.some((r) => r.url === ref.url)) return false;
    set([...items, ref]);
    return true;
  },
  remove(url: string) {
    if (items.some((r) => r.url === url)) set(items.filter((r) => r.url !== url));
  },
  clear() {
    if (items.length) set([]);
  },
  takeUrls(): string[] {
    const urls = items.map((r) => r.url);
    references.clear();
    return urls;
  },
};

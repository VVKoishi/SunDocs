import { onRouteChange } from "../mintlify";

export const SUGGEST_URL = "/sun/suggest";

export type SuggestionState = { path: string; status: "idle" | "loading" | "ready"; items: string[] };

const IDLE: SuggestionState = { path: "", status: "idle", items: [] };
let state: SuggestionState = IDLE;
let controller: AbortController | null = null;
const listeners = new Set<() => void>();

function set(next: SuggestionState) {
  state = next;
  for (const listener of listeners) listener();
}

/** 当前页面的建议问题：切换文档就清空旧的，需要时再向后端（由模型生成）要新的。 */
export const suggestions = {
  get: () => state,
  subscribe(cb: () => void) {
    listeners.add(cb);
    return () => listeners.delete(cb);
  },
  clear() {
    controller?.abort();
    controller = null;
    if (state !== IDLE) set(IDLE);
  },
  load(path: string, fetchImpl: typeof fetch = (...args) => fetch(...args)): void {
    if (!path || (state.path === path && state.status !== "idle")) return;
    controller?.abort();
    const mine = new AbortController();
    controller = mine;
    set({ path, status: "loading", items: [] });
    void (async () => {
      let items: string[] = [];
      try {
        const response = await fetchImpl(`${SUGGEST_URL}?path=${encodeURIComponent(path)}`, { signal: mine.signal });
        const body = response.ok ? await response.json() : null;
        if (Array.isArray(body?.suggestions)) items = body.suggestions.filter((item: unknown) => typeof item === "string" && item);
      } catch {
        // 被取消或接口不可用：不显示建议
      }
      if (controller === mine && !mine.signal.aborted) set({ path, status: "ready", items });
    })();
  },
};

onRouteChange(() => {
  if (state.path && state.path !== location.pathname) suggestions.clear();
});

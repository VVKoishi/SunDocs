import { currentPage, onRouteChange } from "../mintlify";

export const WIDTH_KEY = "sundocs.sidebarWidth";
export const MIN_WIDTH = 320;
export const MAX_WIDTH = 720;
export const DEFAULT_WIDTH = 400;
export const NARROW_BREAKPOINT = 768;

export function clampWidth(width: number): number {
  if (!Number.isFinite(width)) return DEFAULT_WIDTH;
  return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(width)));
}

function storedWidth(): number {
  try {
    const raw = localStorage.getItem(WIDTH_KEY);
    return raw === null ? DEFAULT_WIDTH : clampWidth(Number(raw));
  } catch {
    return DEFAULT_WIDTH;
  }
}

export type PageContext = { path: string; title: string };

export type SidebarState = {
  open: boolean;
  width: number;
  page: PageContext;
  pageDismissed: boolean;
  fab: boolean;
};

let state: SidebarState = {
  open: false,
  width: storedWidth(),
  page: currentPage(),
  pageDismissed: false,
  fab: false,
};
const listeners = new Set<() => void>();

function set(patch: Partial<SidebarState>) {
  state = { ...state, ...patch };
  for (const listener of listeners) listener();
}

export const OPEN_KEY = "sundocs.sidebarOpen";

function rememberOpen(open: boolean) {
  try {
    if (open) sessionStorage.setItem(OPEN_KEY, "1");
    else sessionStorage.removeItem(OPEN_KEY);
  } catch {
    // 存储不可用时只在本页生效
  }
}

/** 整页跳转（例如点来源链接但站内路由不可用）后，按记录把 AI 侧栏重新打开。 */
export function restoreOpen(): void {
  try {
    if (sessionStorage.getItem(OPEN_KEY) === "1") sidebar.open();
  } catch {
    // 忽略
  }
}

export const sidebar = {
  get: () => state,
  subscribe(cb: () => void) {
    listeners.add(cb);
    return () => listeners.delete(cb);
  },
  open: () => {
    rememberOpen(true);
    set({ open: true, page: currentPage() });
  },
  close: () => {
    rememberOpen(false);
    set({ open: false });
  },
  toggle: () => (state.open ? sidebar.close() : sidebar.open()),
  setWidth(width: number) {
    const next = clampWidth(width);
    try {
      localStorage.setItem(WIDTH_KEY, String(next));
    } catch {
      // 存储不可用时只在本页生效
    }
    set({ width: next });
  },
  dismissPage: () => set({ pageDismissed: true }),
  refreshPage() {
    const page = currentPage();
    set({ page, pageDismissed: page.path === state.page.path && state.pageDismissed });
  },
  setFab: (fab: boolean) => {
    if (state.fab !== fab) set({ fab });
  },
  pagePath: (): string | null => (state.pageDismissed ? null : currentPage().path),
};

onRouteChange(() => {
  sidebar.refreshPage();
  setTimeout(() => sidebar.refreshPage(), 300);
});

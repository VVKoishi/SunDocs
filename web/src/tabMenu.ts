import { isInsideSunDocs } from "./shadow";

export const NAV_URL = "/sun/nav";
export const NAV_TTL_MS = 30_000;
export const TAB_SELECTOR = ".nav-tabs-item";

export type NavItem = { name: string; description: string; href: string; pages: string[] };
export type NavTab = { tab: string; items: NavItem[] };

let cache: { at: number; tabs: NavTab[] } | null = null;
let inflight: Promise<NavTab[]> | null = null;

export function resetNavCache(): void {
  cache = null;
  inflight = null;
}

/** 顶部标签页的悬浮目录数据（由后端按发布后的导航生成），短时间内复用，换了文档结构后很快更新。 */
export async function loadNav(fetchImpl: typeof fetch = (...args) => fetch(...args), now: number = Date.now()): Promise<NavTab[]> {
  if (cache && now - cache.at < NAV_TTL_MS) return cache.tabs;
  inflight ??= (async () => {
    try {
      const response = await fetchImpl(NAV_URL, { cache: "no-store" });
      const body = response.ok ? await response.json() : null;
      const tabs: NavTab[] = Array.isArray(body?.tabs) ? body.tabs : [];
      cache = { at: Date.now(), tabs };
      return tabs;
    } catch {
      return cache?.tabs ?? [];
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

export function tabElementOf(target: EventTarget | null): HTMLElement | null {
  const el = target instanceof Element ? target.closest<HTMLElement>(TAB_SELECTOR) : null;
  return el && !isInsideSunDocs(el) ? el : null;
}

export function tabLabel(el: Element): string {
  return (el.textContent ?? "").replace(/\s+/g, " ").trim();
}

export function menuFor(tabs: NavTab[], el: Element): NavTab | null {
  const label = tabLabel(el);
  return tabs.find((tab) => tab.tab === label && tab.items.length > 0) ?? null;
}

/** 给有悬浮目录的标签页打上标记（样式里据此显示小箭头）；Mintlify 重新渲染顶栏后需要重新打。 */
export function markTabs(tabs: NavTab[]): void {
  for (const el of document.querySelectorAll<HTMLElement>(TAB_SELECTOR)) {
    if (isInsideSunDocs(el)) continue;
    const has = menuFor(tabs, el) !== null;
    if (has && !el.hasAttribute("data-sun-menu")) el.setAttribute("data-sun-menu", "");
    else if (!has && el.hasAttribute("data-sun-menu")) el.removeAttribute("data-sun-menu");
  }
}

export function setTabOpen(el: Element | null, open: boolean): void {
  for (const tab of document.querySelectorAll(`${TAB_SELECTOR}[data-sun-open]`)) tab.removeAttribute("data-sun-open");
  if (open && el) el.setAttribute("data-sun-open", "");
}

/** 当前页面属于哪个目录：页面路径对得上某个目录里的页面（目录首页 index 对应 /目录 本身）。 */
export function activeItem(items: NavItem[], pathname: string): NavItem | null {
  let path: string;
  try {
    path = decodeURIComponent(pathname);
  } catch {
    path = pathname;
  }
  path = path.replace(/^\/+|\/+$/g, "");
  const candidates = path === "" ? ["index"] : [path, `${path}/index`];
  return items.find((item) => item.pages.some((page) => candidates.includes(page))) ?? null;
}

export function installTabMarks(): () => void {
  let scheduled = false;
  const run = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      void loadNav().then(markTabs);
    });
  };
  run();
  const observer = new MutationObserver(run);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => observer.disconnect();
}

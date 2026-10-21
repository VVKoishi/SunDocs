import { findSearchButton, isVisible } from "./mintlify";

export const ASK_HOST_ID = "sundocs-ask";

/** 顶栏搜索按钮消失超过这个时间才改用悬浮按钮；切换大导航时 Mintlify 会短暂重绘顶栏。 */
export const FAB_GRACE_MS = 1500;

const warnedPaths = new Set<string>();
let headerHost: HTMLElement | null = null;
let fabTimer: ReturnType<typeof setTimeout> | null = null;
let fabShown = false;

export function resetEntry(): void {
  headerHost = null;
  fabShown = false;
  warnedPaths.clear();
  if (fabTimer) clearTimeout(fabTimer);
  fabTimer = null;
}

function setFab(show: boolean, showFab: (show: boolean) => void, warn: boolean): void {
  if (!show) {
    if (fabTimer) clearTimeout(fabTimer);
    fabTimer = null;
    fabShown = false;
    showFab(false);
    return;
  }
  if (fabShown || fabTimer) return;
  fabTimer = setTimeout(() => {
    fabTimer = null;
    fabShown = true;
    showFab(true);
    if (warn && !warnedPaths.has(location.pathname)) {
      warnedPaths.add(location.pathname);
      console.warn("SunDocs：找不到 Mintlify 顶栏，已改用悬浮按钮");
    }
  }, FAB_GRACE_MS);
}

/**
 * renderHeader 需返回创建好的宿主元素。宿主会被缓存：Mintlify 重绘顶栏把它带出文档后，
 * 直接把同一个宿主（样式已加载、React 已挂载）放回去，而不是重新创建。
 */
export function ensureEntry(
  renderHeader: (parent: Element, before: Node | null) => HTMLElement | void,
  showFab: (show: boolean) => void,
): void {
  const search = findSearchButton();
  const parent = search?.parentElement;
  if (!search || !parent) {
    setFab(true, showFab, true);
    return;
  }
  if (!isVisible(search)) {
    setFab(true, showFab, false);
    return;
  }
  setFab(false, showFab, false);
  const host = headerHost ?? document.getElementById(ASK_HOST_ID);
  if (!host) {
    headerHost = renderHeader(parent, search.nextSibling) ?? null;
  } else {
    headerHost = host;
    if (host.parentElement !== parent) parent.insertBefore(host, search.nextSibling);
  }
}

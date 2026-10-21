export function isVisible(el: Element): boolean {
  const check = (el as Element & { checkVisibility?: () => boolean }).checkVisibility;
  return typeof check === "function" ? check.call(el) : true;
}

/** Mintlify 宽屏用 #search-bar-entry，窄屏（< lg）换成 #search-bar-entry-mobile，另一个被 CSS 隐藏。 */
export function findSearchButtons(): HTMLElement[] {
  const found = new Set<HTMLElement>();
  for (const id of ["search-bar-entry", "search-bar-entry-mobile"]) {
    const el = document.getElementById(id);
    if (el) found.add(el);
  }
  for (const el of document.querySelectorAll<HTMLElement>('button[aria-label="Open search"]')) found.add(el);
  if (found.size === 0) {
    for (const button of document.querySelectorAll<HTMLElement>("header button, #navbar button")) {
      if (/search/i.test(button.textContent ?? "")) found.add(button);
    }
  }
  return [...found];
}

export function findSearchButton(): HTMLElement | null {
  const buttons = findSearchButtons();
  return buttons.find(isVisible) ?? buttons[0] ?? null;
}

export function findContentRoot(): HTMLElement | null {
  return document.getElementById("content-area") ?? document.querySelector("main");
}

export function currentPage(): { path: string; title: string } {
  const h1 = document.getElementById("page-title") ?? document.querySelector("h1");
  const title = h1?.textContent?.trim() || document.title;
  return { path: location.pathname, title };
}

const routeListeners = new Set<() => void>();
let historyPatched = false;

function emitRouteChange() {
  for (const listener of routeListeners) listener();
}

function patchHistory() {
  if (historyPatched) return;
  historyPatched = true;
  for (const method of ["pushState", "replaceState"] as const) {
    const original = history[method];
    history[method] = function (this: History, ...args: Parameters<History["pushState"]>) {
      const before = location.href;
      const result = original.apply(this, args);
      if (location.href !== before) queueMicrotask(emitRouteChange);
      return result;
    };
  }
  window.addEventListener("popstate", emitRouteChange);
}

export function onRouteChange(cb: () => void): () => void {
  patchHistory();
  routeListeners.add(cb);
  return () => routeListeners.delete(cb);
}

export function isDark(): boolean {
  return document.documentElement.classList.contains("dark");
}

export function watchTheme(cb: (dark: boolean) => void): () => void {
  let last = isDark();
  const observer = new MutationObserver(() => {
    const now = isDark();
    if (now !== last) {
      last = now;
      cb(now);
    }
  });
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}

/**
 * Mintlify 的主题色（页面根元素上的 --primary，格式是 "22 163 74"）。Shadow DOM 里的 --primary 是组件库自己的，
 * 不能直接引用，所以在这里读出页面上的值；深色模式用 --primary-light。读不到时用默认绿色。
 */
export function mintlifyPrimary(): string {
  const style = getComputedStyle(document.documentElement);
  const value = style.getPropertyValue(isDark() ? "--primary-light" : "--primary").trim() || style.getPropertyValue("--primary").trim();
  return /^\d+\s+\d+\s+\d+$/.test(value) ? `rgb(${value})` : "rgb(22 163 74)";
}

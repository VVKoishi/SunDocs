import { isDark, watchTheme } from "./mintlify";

export const STYLESHEET_URL = "/sun/static/widget/sun-widget.css";

export type ShadowHost = { host: HTMLElement; root: ShadowRoot; mount: HTMLElement; portal: HTMLElement };

// 共享的可构造样式表：宿主被 Mintlify 重绘带出文档再放回时，<link> 会重新加载而闪出无样式内容；
// adoptedStyleSheets 同步生效，不受挂载/卸载影响。加载完成前先用 <link> 兜底。
let shared: CSSStyleSheet | null = null;
const waiting = new Set<() => void>();

function loadSharedSheet(): void {
  if (typeof CSSStyleSheet === "undefined" || typeof fetch === "undefined") return;
  fetch(STYLESHEET_URL)
    .then((res) => (res.ok ? res.text() : Promise.reject(new Error(String(res.status)))))
    .then((css) => {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(css);
      shared = sheet;
      for (const adopt of waiting) adopt();
      waiting.clear();
    })
    .catch(() => {});
}
loadSharedSheet();

function applyStyles(root: ShadowRoot, hidden: HTMLElement[]): void {
  const reveal = () => hidden.forEach((el) => el.style.removeProperty("visibility"));
  const adopt = () => {
    root.adoptedStyleSheets = [shared!];
    root.querySelector("link")?.remove();
    reveal();
  };
  if (shared) {
    adopt();
    return;
  }
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = STYLESHEET_URL;
  root.prepend(link);
  hidden.forEach((el) => (el.style.visibility = "hidden")); // 样式表异步加载：加载完成前先隐藏，避免闪出无样式的内容
  link.addEventListener("load", reveal, { once: true });
  link.addEventListener("error", reveal, { once: true });
  waiting.add(adopt);
}

export function createShadowHost(id: string, parent: Element = document.body, before: Node | null = null): ShadowHost {
  const host = document.createElement("div");
  host.id = id;
  host.setAttribute("data-sundocs", "");
  const root = host.attachShadow({ mode: "open" });
  const mount = document.createElement("div");
  const portal = document.createElement("div");
  for (const el of [mount, portal]) {
    el.className = "sun-root";
    root.appendChild(el);
  }
  applyStyles(root, [mount, portal]);
  const applyTheme = (dark: boolean) => {
    for (const el of [mount, portal]) el.classList.toggle("dark", dark);
    host.setAttribute("data-theme", dark ? "dark" : "light");
  };
  applyTheme(isDark());
  watchTheme(applyTheme);
  parent.insertBefore(host, before);
  return { host, root, mount, portal };
}

export function isInsideSunDocs(node: Node | null): boolean {
  for (let n: Node | null = node; n; n = n.parentNode ?? (n instanceof ShadowRoot ? n.host : null)) {
    if (n instanceof Element && n.hasAttribute("data-sundocs")) return true;
  }
  return false;
}

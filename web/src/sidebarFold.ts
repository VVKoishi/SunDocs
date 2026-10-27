const HEADERS = "#sidebar-content .sidebar-group-header";
const LINKS = "#sidebar-content a[href]";
export const FOLD_KEY = "sundocs.sidebarFold";
const MARK = "data-sun-active";
// Mintlify 选中项的样式。Windows 上它把侧栏 href 写成反斜杠，和地址栏对不上，data-active 就加不出来。
const ACTIVE_CLASSES = [
  "bg-primary/10",
  "text-primary",
  "[text-shadow:-0.2px_0_0_currentColor,0.2px_0_0_currentColor]",
  "dark:text-primary-light",
  "dark:bg-primary-light/10",
];
const INACTIVE_CLASSES = [
  "hover:bg-gray-600/5",
  "dark:hover:bg-gray-200/5",
  "text-gray-700",
  "hover:text-gray-900",
  "dark:text-gray-400",
  "dark:hover:text-gray-300",
];

function navPath(value: string): string {
  let path = value.split(/[?#]/)[0] ?? "";
  path = path.replaceAll("\\", "/");
  try {
    path = decodeURIComponent(path);
  } catch {
    // 非法转义保持原样
  }
  if (path.length > 1 && path.endsWith("/")) path = path.slice(0, -1);
  return path || "/";
}

/** 把侧栏链接的反斜杠改回正斜杠，并给当前文档补上 Mintlify 的选中样式。 */
export function markSidebarActive(): void {
  const here = navPath(location.pathname);
  for (const link of document.querySelectorAll<HTMLAnchorElement>(LINKS)) {
    const raw = link.getAttribute("href") ?? "";
    if (raw.includes("\\")) link.setAttribute("href", raw.replaceAll("\\", "/"));
    const current = navPath(link.getAttribute("href") ?? "") === here;
    const item = link.closest("li");
    const mintItem = INACTIVE_CLASSES.some((name) => link.classList.contains(name)) || ACTIVE_CLASSES.some((name) => link.classList.contains(name));
    if (current) {
      link.setAttribute(MARK, "");
      if (link.getAttribute("aria-current") !== "page") link.setAttribute("aria-current", "page");
      if (item && !item.hasAttribute("data-active")) item.setAttribute("data-active", "true");
      if (mintItem) {
        for (const name of INACTIVE_CLASSES) link.classList.remove(name);
        for (const name of ACTIVE_CLASSES) link.classList.add(name);
      }
    } else if (link.hasAttribute(MARK)) {
      link.removeAttribute(MARK);
      if (link.getAttribute("aria-current") === "page") link.removeAttribute("aria-current");
      if (item?.getAttribute("data-active") === "true") item.removeAttribute("data-active");
      if (mintItem) {
        for (const name of ACTIVE_CLASSES) link.classList.remove(name);
        for (const name of INACTIVE_CLASSES) link.classList.add(name);
      }
    }
  }
}

// Mintlify 不允许第一层分组折叠（只有嵌套分组可以），这里补上：点分组标题折叠/展开。
// 默认全部展开；用户折叠过的分组一直保持折叠（当前标签页内，刷新也保留），换页不会影响其他分组。
// 唯一例外：换到的页面恰好在被折叠的分组里（例如从搜索或 AI 来源跳过去）时，只把这个分组展开。
let collapsed = load();
let revealFor: string | null = null;

function load(): Set<string> {
  try {
    const raw = sessionStorage.getItem(FOLD_KEY);
    const list: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(list) ? list.filter((item): item is string => typeof item === "string") : []);
  } catch {
    return new Set();
  }
}

function save(): void {
  try {
    sessionStorage.setItem(FOLD_KEY, JSON.stringify([...collapsed]));
  } catch {
    // 存储不可用时只在本页生效
  }
}

export function resetFold(): void {
  collapsed = new Set();
  revealFor = null;
  try {
    sessionStorage.removeItem(FOLD_KEY);
  } catch {
    // 忽略
  }
}

function listOf(header: Element): HTMLElement | null {
  const next = header.nextElementSibling;
  return next instanceof HTMLElement && next.matches("ul.sidebar-group") ? next : null;
}

function keyOf(header: Element): string {
  return (header.textContent ?? "").trim();
}

function toggle(header: HTMLElement): void {
  const key = keyOf(header);
  if (collapsed.has(key)) collapsed.delete(key);
  else collapsed.add(key);
  save();
  applyFold();
}

let lastPath = location.pathname;

export function applyFold(): void {
  markSidebarActive();
  if (location.pathname !== lastPath) {
    lastPath = location.pathname;
    revealFor = location.pathname;
  }
  for (const header of document.querySelectorAll<HTMLElement>(HEADERS)) {
    const list = listOf(header);
    if (!list) continue;
    const key = keyOf(header);
    // 当前页所在的分组：只在刚换页时展开一次，之后用户想折叠就折叠
    if (revealFor === location.pathname && list.querySelector("[data-active]")) {
      if (collapsed.delete(key)) save();
      revealFor = null;
    }
    const open = !collapsed.has(key);
    list.toggleAttribute("data-sun-folded", !open);
    if (header.getAttribute("data-sun-fold") !== (open ? "open" : "closed")) header.setAttribute("data-sun-fold", open ? "open" : "closed");
    header.setAttribute("aria-expanded", String(open));
    if (!header.hasAttribute("role")) {
      header.setAttribute("role", "button");
      header.setAttribute("tabindex", "0");
      header.addEventListener("click", () => toggle(header));
      header.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          toggle(header);
        }
      });
    }
  }
}

export function installSidebarFold(): () => void {
  let scheduled = false;
  const run = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      applyFold();
    });
  };
  run();
  const observer = new MutationObserver(run);
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["href", "class", "data-active"],
  });
  return () => observer.disconnect();
}

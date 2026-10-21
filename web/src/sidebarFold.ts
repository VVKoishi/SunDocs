const HEADERS = "#sidebar-content .sidebar-group-header";
export const FOLD_KEY = "sundocs.sidebarFold";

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
  observer.observe(document.body, { childList: true, subtree: true });
  return () => observer.disconnect();
}

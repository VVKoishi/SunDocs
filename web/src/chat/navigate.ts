import { isInsideSunDocs } from "../shadow";

/** 站内路由换页的最长等待：开发模式下 Mintlify 首次打开某页要现场编译，可能超过十秒；超时才退回整页跳转。 */
export const NAV_TIMEOUT_MS = 15_000;
export const HEADING_TIMEOUT_MS = 4000;
export const HIGHLIGHT_MS = 3000;
const SECTION_LIMIT = 60;
const HEADING_POLL_MS = 100;
const HEADING_HASH = "#sun-heading=";

type NextRouter = { push?: (path: string) => unknown };

function defaultAssign(path: string) {
  location.assign(path);
}

function decodePath(path: string): string {
  try {
    return decodeURIComponent(path);
  } catch {
    return path;
  }
}

function samePath(a: string, b: string): boolean {
  return decodePath(a) === decodePath(b);
}

function visibleHeadingText(el: HTMLElement): string {
  const copy = el.cloneNode(true) as HTMLElement;
  copy.querySelectorAll("a, button, svg").forEach((node) => node.remove());
  return normalize(copy.textContent ?? "");
}

function normalize(text: string): string {
  return text
    .replace(/[\u200b-\u200d\ufeff]/g, "") // Mintlify 在标题前放了零宽空格（用来承载锚点图标）
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[`*_~]/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

function findHeading(heading: string): HTMLElement | null {
  const wanted = normalize(heading);
  if (!wanted) return null;
  const root = document.getElementById("content-area") ?? document.querySelector("main") ?? document.body;
  const candidates = [...root.querySelectorAll<HTMLElement>("h1, h2, h3, h4, h5, h6")].filter((el) => !isInsideSunDocs(el));
  const texts = candidates.map(visibleHeadingText);
  const exact = texts.indexOf(wanted);
  if (exact >= 0) return candidates[exact];
  let best = -1;
  let bestLen = Infinity;
  texts.forEach((text, index) => {
    if (!text || (!text.includes(wanted) && !wanted.includes(text))) return;
    if (text.length < bestLen) {
      best = index;
      bestLen = text.length;
    }
  });
  return best >= 0 ? candidates[best] : null;
}

/** 来源片段对应的块：标题加上它下面、下一个标题之前的内容。 */
function sectionOf(heading: HTMLElement): HTMLElement[] {
  const nodes: HTMLElement[] = [heading];
  // Mintlify 可能把标题包在一层容器里，从最外层只含这个标题的包装开始往后找兄弟
  let start: HTMLElement = heading;
  while (start.parentElement && start.parentElement.children.length === 1 && start.parentElement.id !== "content-area") {
    start = start.parentElement;
  }
  for (let el = start.nextElementSibling; el && nodes.length < SECTION_LIMIT; el = el.nextElementSibling) {
    if (el.matches("h1, h2, h3, h4, h5, h6") || el.querySelector("h1, h2, h3, h4, h5, h6")) break;
    nodes.push(el as HTMLElement);
  }
  return nodes;
}

let clearHighlight: (() => void) | null = null;

/** 高亮来源对应的块几秒钟（样式见 sun-style.css 的 data-sun-hl），然后自动撤掉。 */
export function highlightSection(heading: HTMLElement): void {
  clearHighlight?.();
  const nodes = sectionOf(heading);
  for (const node of nodes) node.setAttribute("data-sun-hl", "");
  const timer = setTimeout(() => clearHighlight?.(), HIGHLIGHT_MS);
  clearHighlight = () => {
    clearTimeout(timer);
    for (const node of nodes) node.removeAttribute("data-sun-hl");
    clearHighlight = null;
  };
}

/** 按标题文字找到正文里的标题并滚动过去（标题可能在换页后才渲染，最多等几秒）；成功后把锚点写进地址栏。 */
export function scrollToHeading(
  heading: string,
  timeoutMs = HEADING_TIMEOUT_MS,
  onPath?: string,
  isCurrent: () => boolean = () => true,
): void {
  const deadline = Date.now() + timeoutMs;
  const attempt = () => {
    if (!isCurrent()) return; // 已经被后一次点击取代，不再动页面
    // 换页时先等地址变到目标页，避免在旧页面上误匹配同名标题
    const el = onPath && !samePath(location.pathname, onPath) ? null : findHeading(heading);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      highlightSection(el);
      if (el.id) history.replaceState(history.state, "", `${location.pathname}${location.search}#${el.id}`);
    } else if (Date.now() < deadline) {
      setTimeout(attempt, HEADING_POLL_MS);
    }
  };
  attempt();
}

/** 整页跳转后，地址里带着 #sun-heading=标题 时继续定位到那个标题。 */
export function resumeHeading(): void {
  if (!location.hash.startsWith(HEADING_HASH)) return;
  try {
    scrollToHeading(decodeURIComponent(location.hash.slice(HEADING_HASH.length)));
  } catch {
    // 地址被截断或编码不对时忽略
  }
}

function withHeading(path: string, heading: string | undefined): string {
  return heading ? `${path.split("#")[0]}${HEADING_HASH}${encodeURIComponent(heading)}` : path;
}

// 每次点击来源都会取代之前还没完成的跳转：快速连点几个来源时，先点的那几个不能在稍后
// （等待路由、等待标题渲染的定时器到期时）再把页面拽回它们的目标位置。
let navToken = 0;

/**
 * 站内跳转。优先用 Mintlify 自己的路由（不刷新页面，AI 侧栏保持打开）；
 * 路由不可用时借用页面里已有的链接，再不行才整页跳转。heading 给出时，换页后滚动到对应标题。
 */
export function navigateInSite(url: string, assign: (path: string) => void = defaultAssign, heading?: string): void {
  const target = new URL(url, location.href);
  if (target.origin !== location.origin) {
    window.open(target.href, "_blank", "noopener");
    return;
  }
  const token = ++navToken;
  const isCurrent = () => token === navToken;
  const startPath = location.pathname;
  const samePage = samePath(target.pathname, location.pathname);
  const path = target.pathname + target.search + target.hash;
  const routePath = decodePath(target.pathname) + target.search;
  if (samePage) {
    if (heading) scrollToHeading(heading, HEADING_TIMEOUT_MS, undefined, isCurrent);
    else if (target.hash) location.hash = target.hash;
    return;
  }

  // 只有"这是最后一次点击，并且页面一直停在原地没动"时才退回整页跳转；
  // 路由已经把页面带到别处（后一次点击，或用户自己点了别的页面）就不要再干预
  const fallback = () => {
    if (isCurrent() && location.pathname === startPath) assign(withHeading(path, heading));
  };
  const router = (window as { next?: { router?: NextRouter } }).next?.router;
  const link = [...document.querySelectorAll<HTMLAnchorElement>("a[href]")].find((a) => {
    const href = a.getAttribute("href")?.split(/[?#]/)[0] ?? "";
    return !isInsideSunDocs(a) && (href === target.pathname || samePath(href, target.pathname));
  });
  if (typeof router?.push === "function") {
    router.push(routePath);
  } else if (link) {
    link.click();
  } else {
    assign(withHeading(path, heading));
    return;
  }
  if (heading) scrollToHeading(heading, HEADING_TIMEOUT_MS + NAV_TIMEOUT_MS, target.pathname, isCurrent);
  setTimeout(fallback, NAV_TIMEOUT_MS);
}

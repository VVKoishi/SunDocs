import { closePageMenu, findCopyExecute } from "./mcpPrompt";

/** 挂在注入的菜单项上，避免 Mintlify 重绘菜单时重复插入。 */
export const SHARE_ITEM_ATTR = "data-sun-share";

export const shareTitle = "Copy Share Link";
const DESCRIPTION = "Copy the short URL for this page";

/** 插在它后面，保持「查看原文」和「复制 MCP」之间。 */
const AFTER_LABEL = "View as Markdown";
const SHARE_ENDPOINT = "/sun/share";

/** 分享的是当前页地址（带中文路径和锚点），服务端换成短码。 */
export function currentSharePath(): string {
  return location.pathname + location.search + location.hash;
}

async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch {
      // 局域网 http 或文档未获得焦点时会被拒，继续用下面的兜底
    }
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "0";
  area.style.left = "0";
  area.style.opacity = "0";
  area.style.pointerEvents = "none";
  document.body.appendChild(area);
  area.focus();
  area.select();
  area.setSelectionRange(0, text.length);
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  document.body.removeChild(area);
  if (!ok) throw new Error("copy failed");
}

export async function createShareLink(path: string, fetcher: typeof fetch = fetch): Promise<string> {
  const response = await fetcher(SHARE_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  const data = (await response.json().catch(() => ({}))) as { url?: string; error?: string };
  if (!response.ok || !data.url) throw new Error(data.error || `HTTP ${response.status}`);
  return data.url;
}

/** 生成短链并复制；交给 Mintlify 的 execute 包一层，成功后主按钮会显示 Copied。 */
async function writeShare(): Promise<void> {
  const url = await createShareLink(currentSharePath());
  await copyText(url);
}

/** 方框 + ↗，和菜单里 View as Markdown 的外链箭头同一套语言。 */
function shareIcon(): SVGSVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 18 18");
  svg.setAttribute("width", "18");
  svg.setAttribute("height", "18");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.5");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "size-4 shrink-0");
  svg.innerHTML =
    '<path d="M11.25 2.25h4.5v4.5"></path>' +
    '<path d="M15.75 2.25 9.75 8.25"></path>' +
    '<path d="M14.25 10.5v3.75a1.5 1.5 0 0 1-1.5 1.5H3.75a1.5 1.5 0 0 1-1.5-1.5V5.25a1.5 1.5 0 0 1 1.5-1.5H7.5"></path>';
  return svg;
}

function buildItem(sample: HTMLElement): HTMLElement | null {
  const title = sample.querySelector(".font-medium");
  const description = sample.querySelector(".text-xs");
  if (!title || !description) return null;
  // 直接克隆同类菜单项，样式、hover、圆角、暗色都跟着 Mintlify 自己走。
  const item = sample.cloneNode(true) as HTMLElement;
  item.removeAttribute("id");
  item.removeAttribute("data-highlighted");
  item.removeAttribute("data-cursor-ref");
  item.tabIndex = -1;
  item.setAttribute(SHARE_ITEM_ATTR, "");
  const copiedTitle = item.querySelector(".font-medium");
  const copiedDescription = item.querySelector(".text-xs");
  if (!copiedTitle || !copiedDescription) return null;
  copiedTitle.textContent = shareTitle;
  copiedDescription.textContent = DESCRIPTION;
  item.querySelector("svg")?.replaceWith(shareIcon());
  item.addEventListener("click", () => {
    // 和 Copy MCP install prompt 一致：先收起下拉，再由 execute 把主按钮改成 Copying… / Copied。
    const execute = findCopyExecute();
    closePageMenu();
    if (execute) void execute(writeShare);
    else void writeShare();
  });
  return item;
}

/** 页面上下文菜单打开时插入分享项。其他菜单不动。 */
export function ensureShareItem(root: ParentNode = document): void {
  for (const menu of root.querySelectorAll<HTMLElement>('[role="menu"]')) {
    if (!(menu.textContent ?? "").includes("Copy page")) continue;
    if (menu.querySelector(`[${SHARE_ITEM_ATTR}]`)) continue;
    const items = [...menu.querySelectorAll<HTMLElement>('[role="menuitem"]')];
    const anchor = items.find((el) => (el.textContent ?? "").includes(AFTER_LABEL));
    const sample = anchor ?? items[0];
    if (!sample) continue;
    const item = buildItem(sample);
    if (!item) continue;
    if (anchor) anchor.insertAdjacentElement("afterend", item);
    else menu.appendChild(item);
  }
}

export function installShareButton(): () => void {
  let scheduled = false;
  const run = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      ensureShareItem();
    });
  };
  run();
  const observer = new MutationObserver(run);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => observer.disconnect();
}

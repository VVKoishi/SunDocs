/** 挂在注入的菜单项上，避免 Mintlify 重绘菜单时重复插入。 */
export const MCP_PROMPT_ATTR = "data-sun-mcp-prompt";

const TITLE = "Copy MCP install prompt";
const DESCRIPTION = "Copy install prompt for agents";

/** useCopyPage 的 execute。源码里有这句，压缩后也还在。 */
const COPY_EXECUTE_MARK = "Copy action timed out";

type Fiber = { memoizedState?: Hook | null; return?: Fiber | null };
type Hook = { memoizedState?: unknown; next?: Hook | null };
type CopyExecute = (action: () => unknown) => Promise<void>;

/** 用户把这段发给自己的 AI。对方知道各客户端的配置方式，这里只给名字和地址。 */
export function mcpInstallPrompt(url: string): string {
  return `Add the HTTP MCP "sundocs" at ${url} to my user config for Cursor, Claude Code, and Codex.`;
}

function promptIcon(): SVGSVGElement {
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
    '<rect x="2.25" y="2.25" width="13.5" height="13.5" rx="2"></rect>' +
    '<path d="M5.25 7.25 7.25 9 5.25 10.75"></path>' +
    '<path d="M9 11.75h3.75"></path>';
  return svg;
}

function pageButton(root: ParentNode): HTMLElement | undefined {
  const buttons = [...root.querySelectorAll<HTMLElement>("#page-context-menu-button")];
  return buttons.find((button) => button.getClientRects().length > 0) ?? buttons[0];
}

/**
 * Copy page、Copy MCP Server、Copy MCP install command 共用 useCopyPage：
 * 先关菜单，再由它把主按钮改成 Copying… / Copied。自定义项不在这个名单里，
 * 所以从主按钮的 React fiber 上把同一个 execute 找出来用。
 */
export function findCopyExecute(root: ParentNode = document): CopyExecute | undefined {
  const button = pageButton(root);
  if (!button) return;
  const key = Object.keys(button).find((name) => name.startsWith("__reactFiber"));
  let fiber = key ? (button as unknown as Record<string, Fiber>)[key] : undefined;
  for (let depth = 0; fiber && depth < 40; depth += 1) {
    let hook = fiber.memoizedState;
    for (let index = 0; hook && index < 40; index += 1) {
      const state = hook.memoizedState;
      const candidates = typeof state === "function" ? [state] : Array.isArray(state) ? state : [];
      for (const candidate of candidates) {
        if (typeof candidate === "function" && candidate.toString().includes(COPY_EXECUTE_MARK)) return candidate as CopyExecute;
      }
      hook = hook.next;
    }
    fiber = fiber.return ?? undefined;
  }
}

async function writePrompt(): Promise<boolean> {
  const write = navigator.clipboard?.writeText?.bind(navigator.clipboard);
  if (!write) return false;
  await write(mcpInstallPrompt(`${location.origin}/mcp`));
  return true;
}

function buildItem(sample: HTMLElement): HTMLElement | null {
  const title = sample.querySelector(".font-medium");
  const description = sample.querySelector(".text-xs");
  if (!title || !description) return null;
  const item = sample.cloneNode(true) as HTMLElement;
  item.removeAttribute("id");
  item.removeAttribute("data-highlighted");
  item.removeAttribute("data-cursor-ref");
  item.tabIndex = -1;
  item.setAttribute(MCP_PROMPT_ATTR, "");
  const copiedTitle = item.querySelector(".font-medium");
  const copiedDescription = item.querySelector(".text-xs");
  if (!copiedTitle || !copiedDescription) return null;
  copiedTitle.textContent = TITLE;
  copiedDescription.textContent = DESCRIPTION;
  item.querySelector("svg")?.replaceWith(promptIcon());
  item.addEventListener("click", () => {
    const execute = findCopyExecute();
    closePageMenu();
    if (execute) void execute(writePrompt);
    else void writePrompt();
  });
  return item;
}

/** 这项不是 Mintlify 注册的菜单项，点它不会走原来的收起逻辑，改为再点一次当前打开的菜单按钮。 */
export function closePageMenu(root: ParentNode = document): void {
  const triggers = [...root.querySelectorAll<HTMLElement>("#page-context-menu [aria-expanded='true']")];
  const visible = triggers.find((trigger) => trigger.getClientRects().length > 0);
  (visible ?? triggers[0])?.click();
}

/** 页面上下文菜单打开时，在末尾加一项。其他菜单不动。 */
export function ensureMcpPrompt(root: ParentNode = document): void {
  for (const menu of root.querySelectorAll<HTMLElement>('[role="menu"]')) {
    if (!(menu.textContent ?? "").includes("Copy page")) continue;
    if (menu.querySelector(`[${MCP_PROMPT_ATTR}]`)) continue;
    const sample = menu.querySelector<HTMLElement>('[role="menuitem"]');
    if (!sample) continue;
    const item = buildItem(sample);
    if (item) menu.appendChild(item);
  }
}

export function installMcpPrompt(): () => void {
  let scheduled = false;
  const run = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      ensureMcpPrompt();
    });
  };
  run();
  const observer = new MutationObserver(run);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => observer.disconnect();
}

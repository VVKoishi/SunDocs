import { MCP_PROMPT_ATTR, ensureMcpPrompt, installMcpPrompt, mcpInstallPrompt } from "@/mcpPrompt";

const MENU =
  '<div id="page-context-menu"><button id="page-context-menu-button" aria-label="Copy page">' +
  '<span class="grid"><span aria-hidden="true" class="invisible col-start-1 row-start-1">Copy page</span>' +
  '<span class="col-start-1 row-start-1">Copy page</span></span></button>' +
  '<button id="more" aria-expanded="true"></button></div>' +
  '<div role="menu">' +
  '<div role="menuitem" id="copy" data-highlighted="">' +
  '<svg class="size-4"></svg>' +
  '<div><div class="text-sm font-medium">Copy page</div>' +
  '<div class="text-xs">Copy page as Markdown for LLMs</div></div>' +
  '<svg class="opacity-0"></svg>' +
  "</div></div>" +
  '<div role="menu"><div role="menuitem"><div class="font-medium">Theme</div><div class="text-xs">Dark</div></div></div>';

const writeText = vi.fn(() => Promise.resolve());

beforeEach(() => {
  document.body.innerHTML = MENU;
  writeText.mockClear();
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
});

it("安装说明里带上当前站点的 MCP 地址，并覆盖三个客户端", () => {
  const text = mcpInstallPrompt("http://10.0.0.8:8000/mcp");
  expect(text).toBe(
    'Add the HTTP MCP "sundocs" at http://10.0.0.8:8000/mcp to my user config for Cursor, Claude Code, and Codex.',
  );
});

it("只加到页面菜单末尾，重复调用不重复插入", () => {
  ensureMcpPrompt();
  ensureMcpPrompt();
  const added = document.querySelectorAll(`[${MCP_PROMPT_ATTR}]`);
  expect(added).toHaveLength(1);
  expect(added[0].textContent).toContain("Copy MCP install prompt");
  expect(added[0].textContent).toContain("Copy install prompt for agents");
  expect(document.querySelectorAll('[role="menu"]')[1].querySelector(`[${MCP_PROMPT_ATTR}]`)).toBeNull();
  expect(document.getElementById("copy")!.textContent).toContain("Copy page");
});

it("点了以后收起菜单并复制，不自己改主按钮文字", async () => {
  const closed = vi.fn();
  document.getElementById("more")!.addEventListener("click", closed);
  ensureMcpPrompt();
  const item = document.querySelector<HTMLElement>(`[${MCP_PROMPT_ATTR}]`)!;
  const button = document.getElementById("page-context-menu-button")!;
  item.click();
  await Promise.resolve();
  expect(closed).toHaveBeenCalledOnce();
  expect(writeText).toHaveBeenCalledWith(mcpInstallPrompt(`${location.origin}/mcp`));
  expect(button.getAttribute("aria-label")).toBe("Copy page");
});

it("交给页面上已有的复制状态机，由它显示 Copied", async () => {
  const order: string[] = [];
  document.getElementById("more")!.addEventListener("click", () => order.push("close"));
  const execute = async (action: () => unknown) => {
    order.push("execute");
    await action();
  };
  Object.defineProperty(execute, "toString", { value: () => 'console.error("Copy action timed out")' });
  const button = document.getElementById("page-context-menu-button")!;
  (button as unknown as Record<string, unknown>)["__reactFiber$test"] = {
    memoizedState: { memoizedState: [execute, []], next: null },
    return: null,
  };
  ensureMcpPrompt();
  document.querySelector<HTMLElement>(`[${MCP_PROMPT_ATTR}]`)!.click();
  await Promise.resolve();
  await Promise.resolve();
  expect(order).toEqual(["close", "execute"]);
  expect(writeText).toHaveBeenCalledWith(mcpInstallPrompt(`${location.origin}/mcp`));
  expect(button.querySelector("span.col-start-1.row-start-1:not([aria-hidden])")!.textContent).toBe("Copy page");
});

it("菜单重新出现时自动补上", async () => {
  const off = installMcpPrompt();
  document.body.innerHTML = MENU;
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(document.querySelector(`[${MCP_PROMPT_ATTR}]`)).not.toBeNull();
  off();
});

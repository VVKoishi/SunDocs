import { createShareLink, currentSharePath, ensureShareItem, SHARE_ITEM_ATTR } from "@/shareButton";

it("分享地址包含中文路径和锚点", () => {
  history.replaceState(null, "", "/docs/%E8%83%8C%E5%8C%85#4-%E8%BD%AC%E7%A7%BB");
  const path = currentSharePath();
  expect(path.startsWith("/docs/%E8%83%8C%E5%8C%85")).toBe(true);
  expect(path.endsWith("#4-%E8%BD%AC%E7%A7%BB")).toBe(true);
});

it("成功后返回短链地址", async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify({ url: "http://x/s/abc1234" }), { status: 200 }));
  await expect(createShareLink("/docs/a", fetcher as unknown as typeof fetch)).resolves.toBe("http://x/s/abc1234");
  expect(fetcher).toHaveBeenCalledWith("/sun/share", expect.objectContaining({ method: "POST" }));
  const body = JSON.parse((fetcher.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
  expect(body).toEqual({ path: "/docs/a" });
});

it("接口报错时抛出服务端给的原因", async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify({ error: "Invalid path" }), { status: 400 }));
  await expect(createShareLink("/docs/a", fetcher as unknown as typeof fetch)).rejects.toThrow("Invalid path");
});

function menuWith(items: string[]): HTMLElement {
  const menu = document.createElement("div");
  menu.setAttribute("role", "menu");
  for (const text of items) {
    const item = document.createElement("div");
    item.setAttribute("role", "menuitem");
    item.innerHTML =
      '<div><svg class="size-4"></svg></div>' +
      `<div><div class="font-medium text-sm">${text}</div>` +
      '<div class="text-xs text-gray-600">desc</div></div>';
    menu.appendChild(item);
  }
  document.body.appendChild(menu);
  return menu;
}

it("插在 View as Markdown 之后，只插一次", async () => {
  const { shareTitle } = await import("@/shareButton");
  const menu = menuWith(["Copy page", "View as Markdown", "Copy MCP Server"]);
  ensureShareItem(document);
  ensureShareItem(document);
  const labels = [...menu.querySelectorAll('[role="menuitem"]')].map(
    (el) => el.querySelector(".font-medium")?.textContent,
  );
  expect(labels).toEqual(["Copy page", "View as Markdown", shareTitle, "Copy MCP Server"]);
  expect(menu.querySelectorAll(`[${SHARE_ITEM_ATTR}]`)).toHaveLength(1);
  menu.remove();
});

it("没有 Copy page 的菜单不动", () => {
  const menu = menuWith(["Something else"]);
  ensureShareItem(document);
  expect(menu.querySelector(`[${SHARE_ITEM_ATTR}]`)).toBeNull();
  menu.remove();
});

beforeEach(() => {
  document.body.innerHTML = "";
});

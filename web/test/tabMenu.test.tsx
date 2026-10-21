import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { TabMenu } from "@/TabMenuView";
import { NAV_TTL_MS, activeItem, loadNav, markTabs, menuFor, resetNavCache, type NavTab } from "@/tabMenu";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const TABS: NavTab[] = [
  {
    tab: "Handbook",
    items: [
      { name: "notes/plans", description: "5 个页面", href: "/notes/plans/a", pages: ["notes/plans/a", "notes/plans/b"] },
      { name: "notes/specs", description: "3 个页面", href: "/notes/specs/c", pages: ["notes/specs/c"] },
    ],
  },
];

const HEADER =
  '<nav><a class="link nav-tabs-item" href="/">Handbook<div class="absolute"></div></a>' +
  '<a class="link nav-tabs-item" href="/ref">reference</a></nav>';

beforeEach(() => {
  resetNavCache();
  document.body.innerHTML = HEADER;
  history.replaceState(null, "", "/notes/specs/c");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function stubFetch(tabs = TABS) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ tabs }), { status: 200, headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("目录数据短时间内复用，过期后重新请求；失败时退回旧数据或空", async () => {
  const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ tabs: TABS }))) as unknown as typeof fetch;
  expect(await loadNav(fetchImpl, 1000)).toEqual(TABS);
  await loadNav(fetchImpl, 1000 + NAV_TTL_MS - 1);
  expect(fetchImpl).toHaveBeenCalledTimes(1);
  const failing = vi.fn(async () => {
    throw new Error("down");
  }) as unknown as typeof fetch;
  expect(await loadNav(failing, Date.now() + NAV_TTL_MS * 10)).toEqual(TABS);
  resetNavCache();
  expect(await loadNav(failing)).toEqual([]);
});

it("只给有悬浮目录的标签页打标记", () => {
  markTabs(TABS);
  const tabs = document.querySelectorAll(".nav-tabs-item");
  expect(tabs[0].hasAttribute("data-sun-menu")).toBe(true);
  expect(tabs[1].hasAttribute("data-sun-menu")).toBe(false);
  expect(menuFor(TABS, tabs[0])?.tab).toBe("Handbook");
  expect(menuFor(TABS, tabs[1])).toBeNull();
  markTabs([]);
  expect(tabs[0].hasAttribute("data-sun-menu")).toBe(false);
});

it("按页面路径找出当前所在的目录，目录首页对应目录路径本身", () => {
  const items = TABS[0].items;
  expect(activeItem(items, "/notes/specs/c")?.name).toBe("notes/specs");
  expect(activeItem(items, "/notes/plans/a/")?.name).toBe("notes/plans");
  expect(activeItem(items, "/nope")).toBeNull();
  const withIndex = [{ name: "g", description: "", href: "/g", pages: ["g/index"] }];
  expect(activeItem(withIndex, "/g")?.name).toBe("g");
  expect(activeItem([{ name: "r", description: "", href: "/", pages: ["index"] }], "/")?.name).toBe("r");
  expect(activeItem(items, "/%E4%B8%AD%E6%96%87")).toBeNull();
});

describe("悬浮目录", () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  async function hover(el: Element) {
    await act(async () => {
      el.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
      await Promise.resolve();
      await Promise.resolve();
    });
  }

  it("鼠标移到有目录的标签页上弹出，标出当前目录，并给标签页打开标记", async () => {
    stubFetch();
    act(() => root.render(<TabMenu />));
    await hover(document.querySelector(".nav-tabs-item")!);
    const items = [...host.querySelectorAll('[role="menuitem"]')];
    expect(items.map((i) => i.textContent)).toEqual(["notes/plans5 个页面", "notes/specs3 个页面"]);
    expect(items[1].className).toContain("bg-accent");
    expect(document.querySelector(".nav-tabs-item")!.hasAttribute("data-sun-open")).toBe(true);
  });

  it("没有目录的标签页不弹出", async () => {
    stubFetch();
    act(() => root.render(<TabMenu />));
    await hover(document.querySelectorAll(".nav-tabs-item")[1]);
    expect(host.querySelector('[role="menu"]')).toBeNull();
  });

  it("点击一项直达该目录的第一篇文档，并关闭弹窗", async () => {
    stubFetch();
    const push = vi.fn((path: string) => history.pushState(null, "", path));
    (window as { next?: unknown }).next = { router: { push } };
    act(() => root.render(<TabMenu />));
    await hover(document.querySelector(".nav-tabs-item")!);
    act(() => (host.querySelectorAll('[role="menuitem"]')[0] as HTMLButtonElement).click());
    expect(push).toHaveBeenCalledWith("/notes/plans/a");
    expect(host.querySelector('[role="menu"]')).toBeNull();
    delete (window as { next?: unknown }).next;
  });

  it("鼠标移开后延迟关闭，移进弹窗则保持；按 Esc 立即关闭", async () => {
    vi.useFakeTimers();
    stubFetch();
    act(() => root.render(<TabMenu />));
    const tab = document.querySelector(".nav-tabs-item")!;
    await hover(tab);
    act(() => {
      tab.dispatchEvent(new MouseEvent("mouseout", { bubbles: true }));
    });
    const menu = host.querySelector('[role="menu"]')!;
    act(() => {
      menu.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
      (menu as HTMLElement).dispatchEvent(new MouseEvent("mouseenter"));
    });
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(host.querySelector('[role="menu"]')).not.toBeNull();
    act(() => {
      tab.dispatchEvent(new MouseEvent("mouseout", { bubbles: true }));
      vi.advanceTimersByTime(1000);
    });
    expect(host.querySelector('[role="menu"]')).toBeNull();
    expect(tab.hasAttribute("data-sun-open")).toBe(false);

    await hover(tab);
    expect(host.querySelector('[role="menu"]')).not.toBeNull();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(host.querySelector('[role="menu"]')).toBeNull();
  });
});

import { FAB_GRACE_MS, ensureEntry, resetEntry } from "@/entry";

beforeEach(() => {
  vi.useFakeTimers();
  resetEntry();
  document.body.innerHTML = "";
});

afterEach(() => {
  vi.useRealTimers();
});

function hide(id: string) {
  (document.getElementById(id) as HTMLElement & { checkVisibility: () => boolean }).checkVisibility = () => false;
}

const NAVBAR =
  '<div id="wide"><button id="search-bar-entry">Search...</button></div>' +
  '<div id="narrow"><button id="search-bar-entry-mobile" aria-label="Open search">Search...</button></div>';

function makeHost() {
  const host = document.createElement("div");
  host.id = "sundocs-ask";
  return host;
}

it("找到顶栏搜索按钮时插入按钮，不显示悬浮按钮", () => {
  document.body.innerHTML = '<div id="bar"><button id="search-bar-entry">Search...</button></div>';
  const renderHeader = vi.fn(() => makeHost());
  const showFab = vi.fn();
  ensureEntry(renderHeader, showFab);
  const [parent, before] = renderHeader.mock.calls[0] as unknown as [Element, Node | null];
  expect(parent).toBe(document.getElementById("bar"));
  expect(before).toBeNull();
  expect(showFab).toHaveBeenLastCalledWith(false);
});

it("找不到顶栏时先等待宽限期，之后才渲染悬浮按钮并警告一次", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const renderHeader = vi.fn();
  const showFab = vi.fn();
  ensureEntry(renderHeader, showFab);
  ensureEntry(renderHeader, showFab);
  expect(showFab).not.toHaveBeenCalledWith(true);
  vi.advanceTimersByTime(FAB_GRACE_MS);
  expect(renderHeader).not.toHaveBeenCalled();
  expect(showFab).toHaveBeenCalledWith(true);
  ensureEntry(renderHeader, showFab);
  expect(warn).toHaveBeenCalledTimes(1);
  expect(warn).toHaveBeenCalledWith("SunDocs：找不到 Mintlify 顶栏，已改用悬浮按钮");
  warn.mockRestore();
});

it("顶栏在宽限期内回来时不会闪出悬浮按钮", () => {
  const showFab = vi.fn();
  ensureEntry(vi.fn(), showFab);
  vi.advanceTimersByTime(FAB_GRACE_MS - 100);
  document.body.innerHTML = '<div id="bar"><button id="search-bar-entry">Search...</button></div>';
  ensureEntry(vi.fn(() => makeHost()), showFab);
  vi.advanceTimersByTime(FAB_GRACE_MS * 2);
  expect(showFab).not.toHaveBeenCalledWith(true);
});

it("窄屏时插到可见的移动端搜索按钮旁", () => {
  document.body.innerHTML = NAVBAR;
  hide("search-bar-entry");
  const renderHeader = vi.fn(() => makeHost());
  const showFab = vi.fn();
  ensureEntry(renderHeader, showFab);
  expect((renderHeader.mock.calls[0] as unknown as [Element])[0]).toBe(document.getElementById("narrow"));
  expect(showFab).toHaveBeenLastCalledWith(false);
});

it("搜索按钮都不可见时延迟显示悬浮按钮，不警告", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  document.body.innerHTML = NAVBAR;
  hide("search-bar-entry");
  hide("search-bar-entry-mobile");
  const renderHeader = vi.fn();
  const showFab = vi.fn();
  ensureEntry(renderHeader, showFab);
  vi.advanceTimersByTime(FAB_GRACE_MS);
  expect(renderHeader).not.toHaveBeenCalled();
  expect(showFab).toHaveBeenCalledWith(true);
  expect(warn).not.toHaveBeenCalled();
  warn.mockRestore();
});

it("宽窄切换时已插入的按钮跟着可见的搜索按钮走", () => {
  document.body.innerHTML = NAVBAR.replace("Search...</button></div>", 'Search...</button><div id="sundocs-ask"></div></div>');
  hide("search-bar-entry");
  const renderHeader = vi.fn();
  ensureEntry(renderHeader, vi.fn());
  expect(renderHeader).not.toHaveBeenCalled();
  const host = document.getElementById("sundocs-ask")!;
  expect(host.parentElement).toBe(document.getElementById("narrow"));
  expect(host.previousElementSibling).toBe(document.getElementById("search-bar-entry-mobile"));
});

it("已插入过的顶栏按钮不重复插入", () => {
  document.body.innerHTML = '<div id="bar"><button id="search-bar-entry">Search...</button><div id="sundocs-ask"></div></div>';
  const renderHeader = vi.fn();
  const showFab = vi.fn();
  ensureEntry(renderHeader, showFab);
  expect(renderHeader).not.toHaveBeenCalled();
  expect(showFab).toHaveBeenLastCalledWith(false);
});

it("Mintlify 重绘顶栏把按钮带走后，复用同一个宿主而不是重新创建", () => {
  document.body.innerHTML = '<div id="bar"><button id="search-bar-entry">Search...</button></div>';
  const host = makeHost();
  const renderHeader = vi.fn(() => {
    document.getElementById("bar")!.appendChild(host);
    return host;
  });
  ensureEntry(renderHeader, vi.fn());
  expect(renderHeader).toHaveBeenCalledTimes(1);

  // Mintlify 整体换掉顶栏容器，宿主随旧容器脱离文档
  document.body.innerHTML = '<div id="bar2"><button id="search-bar-entry">Search...</button></div>';
  expect(host.isConnected).toBe(false);
  ensureEntry(renderHeader, vi.fn());
  expect(renderHeader).toHaveBeenCalledTimes(1);
  expect(host.parentElement).toBe(document.getElementById("bar2"));
  expect(host.previousElementSibling).toBe(document.getElementById("search-bar-entry"));
});

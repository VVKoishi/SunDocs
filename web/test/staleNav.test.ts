import { NAV_TIMEOUT_MS, navigateInSite } from "@/chat/navigate";

let scroll: ReturnType<typeof vi.fn>;

function pageWith(heading: string) {
  document.body.innerHTML = `<div id="content-area"><h2 id="h">${heading}</h2></div>`;
}

beforeEach(() => {
  vi.useFakeTimers();
  history.replaceState(null, "", "/guides/start");
  pageWith("起始页标题");
  scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll as unknown as typeof Element.prototype.scrollIntoView;
});

afterEach(() => {
  vi.useRealTimers();
  delete (window as { next?: unknown }).next;
});

it("连续点了两个来源：先点的那个不会在十几秒后把页面又拽回去（整页跳转）", () => {
  // 路由先把第一次点击忽略，第二次点击换页成功
  const push = vi.fn((path: string) => {
    if (path === "/guides/b") history.pushState(null, "", path);
  });
  (window as { next?: unknown }).next = { router: { push } };
  const assign = vi.fn();
  navigateInSite("/guides/a", assign, "A 小节");
  navigateInSite("/guides/b", assign, "B 小节");
  pageWith("B 小节");
  vi.advanceTimersByTime(NAV_TIMEOUT_MS * 3);
  expect(assign).not.toHaveBeenCalled();
  expect(location.pathname).toBe("/guides/b");
});

it("被后一次点击取代的跳转，之后即使页面又到了它的目标页，也不会再滚动到它的标题", () => {
  const push = vi.fn((path: string) => {
    if (path === "/guides/b") history.pushState(null, "", path);
  });
  (window as { next?: unknown }).next = { router: { push } };
  navigateInSite("/guides/a", vi.fn(), "A 小节");
  navigateInSite("/guides/b", vi.fn(), "B 小节");
  pageWith("B 小节");
  vi.advanceTimersByTime(1000);
  expect(scroll).toHaveBeenCalledTimes(1); // 只滚到了 B

  // 用户之后自己点进 A 页，A 页上恰好也有这个标题
  history.pushState(null, "", "/guides/a");
  pageWith("A 小节");
  vi.advanceTimersByTime(NAV_TIMEOUT_MS);
  expect(scroll).toHaveBeenCalledTimes(1);
});

it("等待期间用户自己去了别的页面，不再强行整页跳转", () => {
  (window as { next?: unknown }).next = { router: { push: vi.fn() } };
  const assign = vi.fn();
  navigateInSite("/guides/a", assign, "A 小节");
  history.pushState(null, "", "/guides/elsewhere");
  vi.advanceTimersByTime(NAV_TIMEOUT_MS + 10);
  expect(assign).not.toHaveBeenCalled();
});

it("等待期间页面没有任何变化，仍然退回整页跳转", () => {
  (window as { next?: unknown }).next = { router: { push: vi.fn() } };
  const assign = vi.fn();
  navigateInSite("/guides/a", assign);
  vi.advanceTimersByTime(NAV_TIMEOUT_MS + 10);
  expect(assign).toHaveBeenCalledWith("/guides/a");
});

it("快速连点同一页内的两个不同小节，只滚到最后一个", () => {
  document.body.innerHTML = '<div id="content-area"><h2 id="x">小节一</h2><h2 id="y">小节二</h2></div>';
  navigateInSite("/guides/start", vi.fn(), "小节一");
  navigateInSite("/guides/start", vi.fn(), "小节二");
  vi.advanceTimersByTime(500);
  expect(location.hash).toBe("#y");
});

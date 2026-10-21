import { NAV_TIMEOUT_MS, navigateInSite } from "@/chat/navigate";

beforeEach(() => {
  vi.useFakeTimers();
  history.replaceState(null, "", "/");
  document.body.innerHTML = "";
});

afterEach(() => vi.useRealTimers());

it("页内没有对应链接时直接整页跳转，不改地址栏", () => {
  const assign = vi.fn();
  navigateInSite("/guides/hidden?x=1#part", assign);
  expect(assign).toHaveBeenCalledWith("/guides/hidden?x=1#part");
  expect(location.pathname).toBe("/");
});

it("有对应链接时点击它，换页成功就不再整页跳转", () => {
  document.body.innerHTML = '<a href="/guides/start">快速开始</a>';
  document.querySelector("a")!.addEventListener("click", (event) => {
    event.preventDefault();
    history.pushState(null, "", "/guides/start");
  });
  const assign = vi.fn();
  navigateInSite("/guides/start", assign);
  vi.advanceTimersByTime(NAV_TIMEOUT_MS + 10);
  expect(location.pathname).toBe("/guides/start");
  expect(assign).not.toHaveBeenCalled();
});

it("点击链接后迟迟没有换页时整页跳转", () => {
  document.body.innerHTML = '<a href="/guides/start">快速开始</a>';
  document.querySelector("a")!.addEventListener("click", (event) => event.preventDefault());
  const assign = vi.fn();
  navigateInSite("/guides/start", assign);
  vi.advanceTimersByTime(NAV_TIMEOUT_MS - 10);
  expect(assign).not.toHaveBeenCalled();
  vi.advanceTimersByTime(20);
  expect(assign).toHaveBeenCalledWith("/guides/start");
});

it("忽略 SunDocs 自身里的同名链接", () => {
  document.body.innerHTML = '<div data-sundocs=""><a href="/guides/start">来源</a></div>';
  const click = vi.fn((event: Event) => event.preventDefault());
  document.querySelector("a")!.addEventListener("click", click);
  const assign = vi.fn();
  navigateInSite("/guides/start", assign);
  expect(click).not.toHaveBeenCalled();
  expect(assign).toHaveBeenCalledWith("/guides/start");
});

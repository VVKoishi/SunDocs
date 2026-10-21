import { NAV_TIMEOUT_MS, navigateInSite, resumeHeading, scrollToHeading } from "@/chat/navigate";

const CONTENT = (extra = "") =>
  '<div id="sidebar-content"><h3>模式 C：离线模式</h3></div>' +
  '<div id="content-area"><h2 id="scene-a">模式 A：在线</h2>' +
  '<h2 id="scene-c">模式 C：离线模式（不提供快捷整理）</h2>' +
  '<h3 id="code">使用 <code>foo()</code> 的 <strong>规则</strong></h3>' + extra + "</div>";

let scroll: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.useFakeTimers();
  history.replaceState(null, "", "/guides/start");
  document.body.innerHTML = CONTENT();
  scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll as unknown as typeof Element.prototype.scrollIntoView;
  delete (window as { next?: unknown }).next;
});

afterEach(() => {
  vi.useRealTimers();
});

it("按标题文字定位正文里的标题，滚动过去并把锚点写进地址栏", () => {
  scrollToHeading("模式 A：在线");
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(scroll.mock.contexts[0]).toBe(document.getElementById("scene-a"));
  expect(location.hash).toBe("#scene-a");
  expect(location.pathname).toBe("/guides/start");
});

it("标题带 Markdown 记号时也能对上，且不会误选侧栏里的同名标题", () => {
  scrollToHeading("使用 `foo()` 的 **规则**");
  expect(scroll.mock.contexts[0]).toBe(document.getElementById("code"));
  scrollToHeading("模式 C：离线模式");
  expect(scroll.mock.contexts[1]).toBe(document.getElementById("scene-c"));
});

it("标题前有零宽空格（Mintlify 的锚点图标位）也能对上", () => {
  document.body.innerHTML = '<div id="content-area"><h3 id="task-6">\u200bStep 6: 收尾核对与验证</h3></div>';
  scrollToHeading("Step 6: 收尾核对与验证");
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(location.hash).toBe("#task-6");
});

it("标题晚一点才渲染出来时会等待", () => {
  document.body.innerHTML = '<div id="content-area"></div>';
  scrollToHeading("新标题");
  vi.advanceTimersByTime(300);
  expect(scroll).not.toHaveBeenCalled();
  document.getElementById("content-area")!.innerHTML = '<h2 id="late">新标题</h2>';
  vi.advanceTimersByTime(200);
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(location.hash).toBe("#late");
});

it("找不到标题时放弃，不报错", () => {
  scrollToHeading("不存在的标题");
  vi.advanceTimersByTime(10_000);
  expect(scroll).not.toHaveBeenCalled();
});

it("同一页面内只滚动，不换页", () => {
  const assign = vi.fn();
  navigateInSite("/guides/start", assign, "模式 A：在线");
  expect(assign).not.toHaveBeenCalled();
  expect(scroll).toHaveBeenCalledTimes(1);
});

it("有 Next 路由时用它换页（不整页刷新），换页后再滚到标题", () => {
  const push = vi.fn((path: string) => {
    history.pushState(null, "", path);
    setTimeout(() => {
      document.getElementById("content-area")!.innerHTML = '<h2 id="target">目标标题</h2>';
    }, 150);
  });
  (window as { next?: unknown }).next = { router: { push } };
  const assign = vi.fn();
  navigateInSite("/guides/other", assign, "目标标题");
  expect(push).toHaveBeenCalledWith("/guides/other");
  vi.advanceTimersByTime(NAV_TIMEOUT_MS + 500);
  expect(assign).not.toHaveBeenCalled();
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(location.pathname).toBe("/guides/other");
  expect(location.hash).toBe("#target");
});

it("路由没有响应时整页跳转，并把标题带在地址里，刷新后继续定位", () => {
  (window as { next?: unknown }).next = { router: { push: vi.fn() } };
  const assign = vi.fn();
  navigateInSite("/guides/other", assign, "目标 标题");
  vi.advanceTimersByTime(NAV_TIMEOUT_MS + 10);
  expect(assign).toHaveBeenCalledWith("/guides/other#sun-heading=" + encodeURIComponent("目标 标题"));

  history.replaceState(null, "", "/guides/other#sun-heading=" + encodeURIComponent("模式 A：在线"));
  resumeHeading();
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(location.hash).toBe("#scene-a");
});

it("没有标题时保持原来的行为", () => {
  const assign = vi.fn();
  navigateInSite("/guides/hidden", assign);
  expect(assign).toHaveBeenCalledWith("/guides/hidden");
});

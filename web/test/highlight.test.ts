import { HIGHLIGHT_MS, NAV_TIMEOUT_MS, highlightSection, navigateInSite, scrollToHeading } from "@/chat/navigate";

const PAGE =
  '<div id="content-area">' +
  '<h2 id="a">先导</h2><p id="a1">先导内容</p>' +
  '<h2 id="b">目标小节</h2><p id="b1">第一段</p><ul id="b2"><li>列表</li></ul><pre id="b3">代码</pre>' +
  '<h3 id="c">子标题</h3><p id="c1">子内容</p>' +
  "</div>";

const marked = () => [...document.querySelectorAll("[data-sun-hl]")].map((el) => el.id);

beforeEach(() => {
  vi.useFakeTimers();
  history.replaceState(null, "", "/guides/start");
  document.body.innerHTML = PAGE;
  Element.prototype.scrollIntoView = vi.fn() as unknown as typeof Element.prototype.scrollIntoView;
  delete (window as { next?: unknown }).next;
});

afterEach(() => {
  vi.useRealTimers();
});

it("高亮标题和它下面、下一个标题之前的整块内容，几秒后撤掉", () => {
  highlightSection(document.getElementById("b")!);
  expect(marked()).toEqual(["b", "b1", "b2", "b3"]);
  vi.advanceTimersByTime(HIGHLIGHT_MS + 10);
  expect(marked()).toEqual([]);
});

it("最后一节也能高亮到内容末尾；再次高亮会先撤掉上一次的", () => {
  highlightSection(document.getElementById("c")!);
  expect(marked()).toEqual(["c", "c1"]);
  highlightSection(document.getElementById("a")!);
  expect(marked()).toEqual(["a", "a1"]);
});

it("标题被包在单独的容器里时，从容器后面的兄弟继续取", () => {
  document.body.innerHTML =
    '<div id="content-area"><div id="w1"><h2 id="x">被包起来的标题</h2></div><p id="x1">内容</p><div id="w2"><h2 id="y">下一个</h2></div></div>';
  highlightSection(document.getElementById("x")!);
  expect(marked()).toEqual(["x", "x1"]);
});

it("跳转到标题时同时高亮对应的块", () => {
  scrollToHeading("目标小节");
  expect(marked()).toEqual(["b", "b1", "b2", "b3"]);
});

it("站内路由换页较慢（超过 1 秒）时继续等待，不会整页刷新", () => {
  const push = vi.fn();
  (window as { next?: unknown }).next = { router: { push } };
  const assign = vi.fn();
  navigateInSite("/guides/other", assign);
  vi.advanceTimersByTime(5000);
  expect(assign).not.toHaveBeenCalled();
  history.pushState(null, "", "/guides/other"); // 编译完成，路由终于换页
  vi.advanceTimersByTime(NAV_TIMEOUT_MS);
  expect(assign).not.toHaveBeenCalled();
});

it("路由始终没有响应才整页跳转", () => {
  (window as { next?: unknown }).next = { router: { push: vi.fn() } };
  const assign = vi.fn();
  navigateInSite("/guides/other", assign);
  vi.advanceTimersByTime(NAV_TIMEOUT_MS + 10);
  expect(assign).toHaveBeenCalledWith("/guides/other");
});

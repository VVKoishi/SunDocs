import { FOLD_KEY, applyFold, installSidebarFold, resetFold } from "@/sidebarFold";

const SIDEBAR = (activeIn: "plans" | "specs" | null) =>
  '<div id="sidebar-content"><div id="navigation-items">' +
  '<div><ul class="sidebar-group"><li data-title="index"><a href="/">首页</a></li></ul></div>' +
  '<div><div class="sidebar-group-header"><h3 class="sidebar-title"><span>notes/plans</span></h3></div>' +
  `<ul class="sidebar-group"><li${activeIn === "plans" ? " data-active" : ""}><a href="/p/a">a</a></li></ul></div>` +
  '<div><div class="sidebar-group-header"><h3 class="sidebar-title"><span>notes/specs</span></h3></div>' +
  `<ul class="sidebar-group"><li${activeIn === "specs" ? " data-active" : ""}><a href="/s/c">c</a></li></ul></div>` +
  "</div></div>";

const headers = () => [...document.querySelectorAll<HTMLElement>(".sidebar-group-header")];
const lists = () => [...document.querySelectorAll<HTMLElement>("ul.sidebar-group")];
const folded = () => lists().map((ul) => ul.hasAttribute("data-sun-folded"));

function goTo(path: string, activeIn: "plans" | "specs" | null) {
  history.replaceState(null, "", path);
  document.body.innerHTML = SIDEBAR(activeIn);
  applyFold();
}

beforeEach(() => {
  resetFold();
  sessionStorage.clear();
  history.replaceState(null, "", "/s/c");
  document.body.innerHTML = SIDEBAR("specs");
  applyFold();
});

it("默认全部展开，没有标题的根页面列表不受影响", () => {
  expect(folded()).toEqual([false, false, false]);
  expect(headers().map((h) => h.getAttribute("aria-expanded"))).toEqual(["true", "true"]);
  expect(headers().map((h) => h.getAttribute("data-sun-fold"))).toEqual(["open", "open"]);
});

it("点分组标题可以折叠和展开，互不影响", () => {
  headers()[0].click();
  expect(folded()).toEqual([false, true, false]);
  headers()[1].click();
  expect(folded()).toEqual([false, true, true]);
  headers()[0].click();
  expect(folded()).toEqual([false, false, true]);
});

it("键盘 Enter 和空格同样可用", () => {
  headers()[0].dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  expect(folded()[1]).toBe(true);
  headers()[0].dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true }));
  expect(folded()[1]).toBe(false);
});

it("在不同分组的页面之间来回点，不会让其他分组展开或折叠", () => {
  goTo("/p/a", "plans");
  expect(folded()).toEqual([false, false, false]);
  goTo("/s/c", "specs");
  expect(folded()).toEqual([false, false, false]);

  headers()[1].click(); // 用户折叠 specs
  expect(folded()).toEqual([false, false, true]);
  goTo("/p/a", "plans");
  expect(folded()).toEqual([false, false, true]);
  goTo("/p/b", "plans");
  expect(folded()).toEqual([false, false, true]);
});

it("换页过程中 Mintlify 先后更新地址和 data-active 时，状态也不乱", () => {
  history.replaceState(null, "", "/p/a");
  document.body.innerHTML = SIDEBAR(null);
  applyFold();
  document.body.innerHTML = SIDEBAR("plans");
  applyFold();
  document.body.innerHTML = SIDEBAR("plans");
  applyFold();
  expect(folded()).toEqual([false, false, false]);
});

it("跳到被折叠的分组里的页面时，只展开那个分组，其他保持用户的选择", () => {
  headers()[0].click();
  headers()[1].click();
  expect(folded()).toEqual([false, true, true]);
  goTo("/s/c", "specs");
  goTo("/s/d", "specs");
  expect(folded()).toEqual([false, true, false]);
});

it("同一页内 Mintlify 重新渲染侧栏后，用户的折叠选择保留", () => {
  headers()[0].click();
  document.body.innerHTML = SIDEBAR("specs");
  applyFold();
  expect(folded()).toEqual([false, true, false]);
});

it("折叠状态记在当前标签页里，刷新后保留", () => {
  headers()[0].click();
  expect(JSON.parse(sessionStorage.getItem(FOLD_KEY)!)).toEqual(["notes/plans"]);
});

it("侧栏被重新渲染后自动重新应用", async () => {
  const off = installSidebarFold();
  document.body.innerHTML = SIDEBAR("specs");
  await new Promise((r) => setTimeout(r, 50));
  expect(headers().map((h) => h.getAttribute("data-sun-fold"))).toEqual(["open", "open"]);
  off();
});

it("反斜杠链接也能标出当前文档", () => {
  history.replaceState(null, "", "/docs/%E8%83%8C%E5%8C%85%E9%81%93%E5%85%B7/%E8%A7%84%E5%88%99");
  document.body.innerHTML =
    '<div id="sidebar-content"><ul class="sidebar-group">' +
    '<li><a class="text-gray-700 hover:text-gray-900" href="/docs\\背包道具\\规则">规则</a></li>' +
    '<li><a class="text-gray-700" href="/docs/其他">其他</a></li>' +
    "</ul></div>";
  applyFold();
  const current = document.querySelector<HTMLAnchorElement>("#sidebar-content a")!;
  expect(current.getAttribute("href")).toBe("/docs/背包道具/规则");
  expect(current.getAttribute("aria-current")).toBe("page");
  expect(current.classList.contains("bg-primary/10")).toBe(true);
  expect(current.classList.contains("text-gray-700")).toBe(false);
  expect(current.closest("li")?.hasAttribute("data-active")).toBe(true);
  expect(document.querySelectorAll("[data-active]")).toHaveLength(1);
});

it("不在侧栏里的同名元素不受影响", () => {
  document.body.insertAdjacentHTML("beforeend", '<div class="sidebar-group-header"><span>外面</span></div><ul class="sidebar-group"></ul>');
  applyFold();
  const outside = document.body.lastElementChild as HTMLElement;
  expect(outside.hasAttribute("data-sun-folded")).toBe(false);
});

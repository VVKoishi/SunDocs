import { sidebar } from "@/chat/store";

beforeEach(() => {
  vi.useFakeTimers();
  history.replaceState(null, "", "/guides/start");
  document.body.innerHTML = '<h1 id="page-title">快速开始</h1>';
  sidebar.refreshPage();
});

afterEach(() => vi.useRealTimers());

it("换到别的页面后恢复当前页面标签", async () => {
  sidebar.dismissPage();
  expect(sidebar.pagePath()).toBeNull();
  history.pushState(null, "", "/");
  document.body.innerHTML = '<h1 id="page-title">首页</h1>';
  await Promise.resolve();
  expect(sidebar.get().pageDismissed).toBe(false);
  expect(sidebar.get().page).toEqual({ path: "/", title: "首页" });
});

it("只改 hash（点页内目录）时保持用户去掉的标签", async () => {
  sidebar.dismissPage();
  history.pushState(null, "", "/guides/start#install");
  await Promise.resolve();
  vi.advanceTimersByTime(400);
  expect(sidebar.get().pageDismissed).toBe(true);
  expect(sidebar.pagePath()).toBeNull();
});

it("换页后 300ms 内去掉的标签不会被延迟刷新恢复", async () => {
  history.pushState(null, "", "/");
  await Promise.resolve();
  sidebar.dismissPage();
  vi.advanceTimersByTime(400);
  expect(sidebar.get().pageDismissed).toBe(true);
});

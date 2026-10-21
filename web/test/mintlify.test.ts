import { currentPage, mintlifyPrimary, onRouteChange, watchTheme } from "@/mintlify";

beforeEach(() => {
  document.body.innerHTML = "";
  document.title = "文档站";
  document.documentElement.className = "light";
});

it("pushState 触发 onRouteChange", async () => {
  const cb = vi.fn();
  const off = onRouteChange(cb);
  history.pushState(null, "", "/guides/start");
  await Promise.resolve();
  expect(cb).toHaveBeenCalledTimes(1);
  history.replaceState(null, "", "/guides/start");
  await Promise.resolve();
  expect(cb).toHaveBeenCalledTimes(1);
  window.dispatchEvent(new PopStateEvent("popstate"));
  expect(cb).toHaveBeenCalledTimes(2);
  off();
  history.pushState(null, "", "/");
  await Promise.resolve();
  expect(cb).toHaveBeenCalledTimes(2);
});

it("currentPage 取 h1，缺失时取 document.title", () => {
  history.replaceState(null, "", "/guides/start");
  expect(currentPage()).toEqual({ path: "/guides/start", title: "文档站" });
  document.body.innerHTML = '<h1 id="page-title"> 快速开始 </h1>';
  expect(currentPage()).toEqual({ path: "/guides/start", title: "快速开始" });
});

it("watchTheme 感知 dark 类变化", async () => {
  const cb = vi.fn();
  const off = watchTheme(cb);
  document.documentElement.className = "dark";
  await new Promise((r) => setTimeout(r, 0));
  expect(cb).toHaveBeenLastCalledWith(true);
  document.documentElement.className = "light";
  await new Promise((r) => setTimeout(r, 0));
  expect(cb).toHaveBeenLastCalledWith(false);
  off();
});


it("mintlifyPrimary 读取页面上的主题色，深色模式用 --primary-light，读不到时给默认值", () => {
  const root = document.documentElement;
  expect(mintlifyPrimary()).toBe("rgb(22 163 74)");
  root.style.setProperty("--primary", "0 61 255");
  root.style.setProperty("--primary-light", "69 122 255");
  expect(mintlifyPrimary()).toBe("rgb(0 61 255)");
  root.className = "dark";
  expect(mintlifyPrimary()).toBe("rgb(69 122 255)");
  root.style.setProperty("--primary", "oklch(0.5 0.2 200)");
  root.style.removeProperty("--primary-light");
  expect(mintlifyPrimary()).toBe("rgb(22 163 74)");
  root.style.removeProperty("--primary");
  root.className = "light";
});

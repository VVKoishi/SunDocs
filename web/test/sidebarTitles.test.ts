import { installSidebarTitles, titleSidebarItems } from "@/sidebarTitles";

const SIDEBAR =
  '<div id="sidebar-content">' +
  '<div class="sidebar-group-header"><h3 class="sidebar-title"><span>notes/specs</span></h3></div>' +
  '<ul><li><a href="/a"><div><div><span class="break-words"> 2026-10-16-gadget-design </span></div></div></a></li>' +
  '<li><button><span class="break-words">部署</span></button></li></ul></div>' +
  '<a href="/outside">不在侧栏里</a>';

beforeEach(() => {
  document.body.innerHTML = SIDEBAR;
});

it("给侧栏里的页面、分组按钮和分组标题加上完整名称的悬浮提示", () => {
  titleSidebarItems();
  expect(document.querySelector('#sidebar-content a')!.getAttribute("title")).toBe("2026-10-16-gadget-design");
  expect(document.querySelector("#sidebar-content button")!.getAttribute("title")).toBe("部署");
  expect(document.querySelector(".sidebar-group-header")!.getAttribute("title")).toBe("notes/specs");
  expect(document.querySelector('a[href="/outside"]')!.hasAttribute("title")).toBe(false);
});

it("名称变化后更新提示，没有变化时不重复写", () => {
  titleSidebarItems();
  const link = document.querySelector("#sidebar-content a")!;
  link.querySelector("span")!.textContent = "新名字";
  titleSidebarItems();
  expect(link.getAttribute("title")).toBe("新名字");
  const set = vi.spyOn(link, "setAttribute");
  titleSidebarItems();
  expect(set).not.toHaveBeenCalled();
});

it("侧栏被 Mintlify 重新渲染后自动补上提示", async () => {
  const off = installSidebarTitles();
  document.body.innerHTML = SIDEBAR.replace("2026-10-16-gadget-design", "换了一批页面");
  await new Promise((r) => setTimeout(r, 50));
  expect(document.querySelector("#sidebar-content a")!.getAttribute("title")).toBe("换了一批页面");
  off();
});

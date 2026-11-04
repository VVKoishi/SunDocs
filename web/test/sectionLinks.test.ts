import { ensureSectionLinks, installSectionLinks } from "@/sectionLinks";

const PAGE =
  '<div id="content-area">' +
  '<h1 id="page-title">背包道具容器转移规则</h1>' +
  '<h2 id="4-落点规则">\u200b 4. 落点规则</h2>' +
  '<h3 id="4-1-落点规则表">\u200b 4.1 落点规则表</h3>' +
  '<h3 id="4-4-被动移动与原子性">\u200b 4.4 被动移动与原子性</h3>' +
  '<h3 id="4-5-容器缩容">\u200b 4.5 容器缩容</h3>' +
  "<table><tbody>" +
  "<tr><td>详见 §4.4</td></tr>" +
  "<tr><td>没有移动物品，详见 §4.5</td></tr>" +
  "<tr><td>§4.1 保留 6 行配置仅作参考</td></tr>" +
  "<tr><td>版本 4.4 不是节引用</td></tr>" +
  "<tr><td>不存在的 <code>§9.9</code> 与正文 §9.9</td></tr>" +
  '<tr><td>已有链接 <a href="#old">§4.4</a></td></tr>' +
  "</tbody></table>" +
  "</div>" +
  '<nav><a href="#4-4-被动移动与原子性">§4.4</a></nav>';

beforeEach(() => {
  document.body.innerHTML = PAGE;
});

it("把正文里的 §编号 链到本页对应标题", () => {
  ensureSectionLinks();
  const links = [...document.querySelectorAll<HTMLAnchorElement>("#content-area a[data-sun-sec]")];
  expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["§4.4", "#4-4-被动移动与原子性"],
    ["§4.5", "#4-5-容器缩容"],
    ["§4.1", "#4-1-落点规则表"],
  ]);
});

it("不改无 § 的编号、代码块、已有链接，也不碰 content-area 外的文本", () => {
  ensureSectionLinks();
  const cells = [...document.querySelectorAll("#content-area td")].map((td) => td.innerHTML);
  expect(cells[3]).toBe("版本 4.4 不是节引用");
  expect(cells[4]).toBe("不存在的 <code>§9.9</code> 与正文 §9.9");
  expect(cells[5]).toBe('已有链接 <a href="#old">§4.4</a>');
  expect(document.querySelector("nav a")!.hasAttribute("data-sun-sec")).toBe(false);
});

it("重复执行不会叠多层链接", () => {
  ensureSectionLinks();
  ensureSectionLinks();
  expect(document.querySelectorAll("#content-area a[data-sun-sec]")).toHaveLength(3);
  expect(document.querySelector("#content-area a[data-sun-sec] a")).toBeNull();
});

it("Mintlify 重绘正文后自动补上链接", async () => {
  const off = installSectionLinks();
  document.body.innerHTML = PAGE.replace("详见 §4.4", "补充说明 §4.4");
  await new Promise((r) => setTimeout(r, 50));
  const link = document.querySelector<HTMLAnchorElement>("#content-area a[data-sun-sec]");
  expect(link?.textContent).toBe("§4.4");
  expect(link?.getAttribute("href")).toBe("#4-4-被动移动与原子性");
  off();
});

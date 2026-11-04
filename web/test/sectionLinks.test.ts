import { ensureSectionLinks } from "@/sectionLinks";

beforeEach(() => {
  document.body.innerHTML =
    '<div id="content-area">' +
    '<h3 id="4-1-落点规则表">\u200b 4.1 落点规则表</h3>' +
    '<h3 id="4-4-被动移动与原子性">\u200b 4.4 被动移动与原子性</h3>' +
    "<p>详见 §4.4；版本 4.4；<code>§9.9</code>；正文 §9.9；已有 <a href=\"#old\">§4.4</a></p>" +
    "</div>" +
    '<nav><a href="#4-4-被动移动与原子性">§4.4</a></nav>';
});

it("把正文 §编号 链到本页标题，并跳过裸数字、代码、已有链接与区外文本", () => {
  ensureSectionLinks();
  ensureSectionLinks();

  const links = [...document.querySelectorAll<HTMLAnchorElement>("#content-area a[data-sun-sec]")];
  expect(links).toHaveLength(1);
  expect(links[0].textContent).toBe("§4.4");
  expect(links[0].getAttribute("href")).toBe("#4-4-被动移动与原子性");

  const html = document.querySelector("#content-area p")!.innerHTML;
  expect(html).toContain("版本 4.4");
  expect(html).toContain("<code>§9.9</code>");
  expect(html).toContain("正文 §9.9");
  expect(html).toContain('<a href="#old">§4.4</a>');
  expect(document.querySelector("nav a")!.hasAttribute("data-sun-sec")).toBe(false);
});

import { selectionQuote } from "@/chat/selection";
import { createShadowHost } from "@/shadow";

beforeEach(() => {
  document.body.innerHTML = '<nav id="nav">导航</nav><div id="content-area"><p id="p">  第一段正文  </p><p id="q">第二段</p></div>';
  window.getSelection()?.removeAllRanges();
});

function select(start: Node, startOffset: number, end: Node, endOffset: number): Selection {
  const range = document.createRange();
  range.setStart(start, startOffset);
  range.setEnd(end, endOffset);
  const sel = window.getSelection()!;
  sel.removeAllRanges();
  sel.addRange(range);
  return sel;
}

const root = () => document.getElementById("content-area");
const text = (id: string) => document.getElementById(id)!.firstChild!;

it("正文内的选区返回文本", () => {
  const sel = select(text("p"), 0, text("q"), 3);
  const quote = selectionQuote(sel, root());
  expect(quote?.text).toBe("第一段正文  第二段");
  expect(quote?.rect).toBeDefined();
});

it("跨出正文的选区返回 null", () => {
  const sel = select(text("nav"), 0, text("p"), 4);
  expect(selectionQuote(sel, root())).toBeNull();
});

it("SunDocs 自身内的选区返回 null", () => {
  const host = createShadowHost("sundocs-test", root()!);
  const inner = document.createElement("span");
  inner.textContent = "侧栏里的字";
  host.host.appendChild(inner);
  const sel = select(inner.firstChild!, 0, inner.firstChild!, 5);
  expect(sel.toString()).toBe("侧栏里的字");
  expect(selectionQuote(sel, root())).toBeNull();
});

it("超过 2000 字时截断并加省略号", () => {
  document.getElementById("p")!.textContent = "字".repeat(2500);
  const sel = select(text("p"), 0, text("p"), 2500);
  const quote = selectionQuote(sel, root())!;
  expect(quote.text).toHaveLength(2001);
  expect(quote.text.endsWith("…")).toBe(true);
});

it("空白选区返回 null", () => {
  const sel = select(text("p"), 0, text("p"), 2);
  expect(selectionQuote(sel, root())).toBeNull();
  expect(selectionQuote(null, root())).toBeNull();
  const collapsed = select(text("p"), 3, text("p"), 3);
  expect(selectionQuote(collapsed, root())).toBeNull();
  expect(selectionQuote(select(text("p"), 0, text("p"), 6), null)).toBeNull();
});

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { SourceList, SOURCES_COLLAPSED } from "@/chat/Sources";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const make = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ type: "source" as const, id: String(i + 1), url: `/p${i}`, title: `文档 ${i + 1}` }));

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

it("来源不多时全部显示，没有展开按钮", () => {
  act(() => root.render(<SourceList sources={make(SOURCES_COLLAPSED)} />));
  expect(host.querySelectorAll("a")).toHaveLength(SOURCES_COLLAPSED);
  expect(host.querySelector("button")).toBeNull();
});

it("来源很多时默认只显示前几条，点按钮展开全部，再点收起", () => {
  act(() => root.render(<SourceList sources={make(31)} />));
  expect(host.querySelectorAll("a")).toHaveLength(SOURCES_COLLAPSED);
  const toggle = host.querySelector("button") as HTMLButtonElement;
  expect(toggle.textContent).toBe(`Show all 31 sources`);
  act(() => toggle.click());
  expect(host.querySelectorAll("a")).toHaveLength(31);
  expect(host.querySelector("button")!.textContent).toBe("Show less");
  act(() => (host.querySelector("button") as HTMLButtonElement).click());
  expect(host.querySelectorAll("a")).toHaveLength(SOURCES_COLLAPSED);
});

it("没有来源时什么都不渲染", () => {
  act(() => root.render(<SourceList sources={[]} />));
  expect(host.textContent).toBe("");
});

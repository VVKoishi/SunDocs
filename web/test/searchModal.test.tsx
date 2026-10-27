import { act } from "react";
import { createRoot } from "react-dom/client";
import { SearchModal, searchModal } from "@/search/SearchModal";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("Esc 关闭搜索弹窗", async () => {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(<SearchModal />));
  await act(async () => searchModal.open());
  expect(container.querySelector(".sun-search-panel")).not.toBeNull();
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  });
  expect(searchModal.get().open).toBe(false);
  expect(container.querySelector(".DocSearch-Modal")).toBeNull();
  await act(async () => root.unmount());
});

it("焦点离开输入框后，上下键仍切换结果，Enter 打开当前项", async () => {
  const hits = [
    { path: "docs/a.md", url: "/docs/a", title: "甲", heading: "第一节", snippet: "甲内容" },
    { path: "docs/b.md", url: "/docs/b", title: "乙", heading: "第二节", snippet: "乙内容" },
  ];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (String(url).includes("/sun/search")) return { ok: true, json: async () => ({ hits }) };
      return { ok: true, body: null, json: async () => ({}) };
    }),
  );
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(<SearchModal />));
  await act(async () => searchModal.open());
  const input = container.querySelector("input")!;
  await act(async () => {
    const proto = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!;
    proto.set!.call(input, "规则");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 350));
  });
  const buttons = () => [...container.querySelectorAll(".sun-search-hits button")];
  expect(buttons()).toHaveLength(2);
  input.blur();
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true, cancelable: true }));
  });
  expect(buttons()[1].classList.contains("is-active")).toBe(true);
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true, cancelable: true }));
  });
  expect(buttons()[0].classList.contains("is-active")).toBe(true);
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  });
  expect(searchModal.get().open).toBe(false);
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

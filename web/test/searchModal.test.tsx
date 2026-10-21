import { act } from "react";
import { createRoot } from "react-dom/client";
import { SearchModal, searchModal } from "@/search/SearchModal";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("Esc 关闭搜索弹窗", async () => {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(<SearchModal onAskAi={() => {}} />));
  await act(async () => searchModal.open());
  expect(container.querySelector(".DocSearch-Modal")).not.toBeNull();
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  });
  expect(searchModal.get().open).toBe(false);
  expect(container.querySelector(".DocSearch-Modal")).toBeNull();
  await act(async () => root.unmount());
});

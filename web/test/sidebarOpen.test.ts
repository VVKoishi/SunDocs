import { OPEN_KEY, restoreOpen, sidebar } from "@/chat/store";

beforeEach(() => {
  sessionStorage.clear();
  sidebar.close();
});

it("打开和关闭会记在当前标签页里", () => {
  sidebar.open();
  expect(sessionStorage.getItem(OPEN_KEY)).toBe("1");
  sidebar.close();
  expect(sessionStorage.getItem(OPEN_KEY)).toBeNull();
});

it("整页跳转后根据记录自动重新打开", () => {
  sessionStorage.setItem(OPEN_KEY, "1");
  expect(sidebar.get().open).toBe(false);
  restoreOpen();
  expect(sidebar.get().open).toBe(true);
});

it("没有记录时保持关闭", () => {
  restoreOpen();
  expect(sidebar.get().open).toBe(false);
});

it("存储不可用时照常开关", () => {
  const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("denied");
  });
  expect(() => sidebar.open()).not.toThrow();
  expect(sidebar.get().open).toBe(true);
  spy.mockRestore();
});

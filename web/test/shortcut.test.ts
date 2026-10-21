import { installAskShortcut, isMac, shortcutLabel } from "@/chat/shortcut";

function press(target: EventTarget, opts: KeyboardEventInit) {
  const event = new KeyboardEvent("keydown", { key: "i", bubbles: true, composed: true, cancelable: true, ...opts });
  target.dispatchEvent(event);
  return event;
}

it("Ctrl+I 和 ⌘I 切换侧栏并阻止默认行为", () => {
  const toggle = vi.fn();
  const off = installAskShortcut(toggle);
  expect(press(document.body, { ctrlKey: true }).defaultPrevented).toBe(true);
  press(document.body, { metaKey: true, key: "I" });
  expect(toggle).toHaveBeenCalledTimes(2);
  off();
});

it("带 Shift / Alt 或不带修饰键时不触发", () => {
  const toggle = vi.fn();
  const off = installAskShortcut(toggle);
  press(document.body, { ctrlKey: true, shiftKey: true });
  press(document.body, { ctrlKey: true, altKey: true });
  press(document.body, {});
  expect(toggle).not.toHaveBeenCalled();
  off();
});

it("在 shadow DOM 内的输入框里同样生效", () => {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const input = document.createElement("textarea");
  host.attachShadow({ mode: "open" }).appendChild(input);
  const toggle = vi.fn();
  const off = installAskShortcut(toggle);
  press(input, { ctrlKey: true });
  expect(toggle).toHaveBeenCalledTimes(1);
  off();
});

it("卸载后不再触发", () => {
  const toggle = vi.fn();
  installAskShortcut(toggle)();
  press(document.body, { ctrlKey: true });
  expect(toggle).not.toHaveBeenCalled();
});

it("按平台显示快捷键", () => {
  expect(isMac({ platform: "MacIntel", userAgent: "" })).toBe(true);
  expect(isMac({ platform: "", userAgent: "Mozilla/5.0 (iPad; CPU OS 17_0)" })).toBe(true);
  expect(isMac({ platform: "Win32", userAgent: "Windows NT 10.0" })).toBe(false);
  expect(shortcutLabel(true)).toBe("⌘I");
  expect(shortcutLabel(false)).toBe("Ctrl I");
});

import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const source = readFileSync(resolve(process.cwd(), "../sundocs/static/sun-loader.js"), "utf8");

let copied: string | null;
let execResult: boolean;
const execCommand = vi.fn((cmd: string) => {
  const area = document.querySelector("textarea");
  if (cmd === "copy" && execResult) copied = area?.value ?? null;
  return execResult;
});

function runLoader({ secure }: { secure: boolean }) {
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: secure });
  new Function(source)();
}

beforeEach(() => {
  copied = null;
  execResult = true;
  execCommand.mockClear();
  (document as unknown as { execCommand: typeof execCommand }).execCommand = execCommand;
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  Object.defineProperty(window, "ClipboardItem", { configurable: true, writable: true, value: undefined });
  document.getElementById("sundocs-widget-script")?.remove();
});

it("非安全上下文下按 Mintlify 的方式复制（new ClipboardItem + clipboard.write）", async () => {
  runLoader({ secure: false });
  const item = new ClipboardItem({ "text/plain": new Blob(["# 快速开始"], { type: "text/plain" }) });
  expect(item.types).toEqual(["text/plain"]);
  await navigator.clipboard.write([item]);
  expect(copied).toBe("# 快速开始");
});

it("非安全上下文下替换浏览器自带但不可用的 clipboard", async () => {
  const broken = { writeText: vi.fn(async () => Promise.reject(new Error("denied"))) };
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: broken });
  runLoader({ secure: false });
  expect(navigator.clipboard).not.toBe(broken);
  await navigator.clipboard.writeText("abc");
  expect(copied).toBe("abc");
});

it("已有 ClipboardItem 时不覆盖", () => {
  class Native {}
  Object.defineProperty(window, "ClipboardItem", { configurable: true, writable: true, value: Native });
  runLoader({ secure: false });
  expect(window.ClipboardItem).toBe(Native);
});

it("非安全上下文下补上 clipboard.writeText", async () => {
  runLoader({ secure: false });
  await navigator.clipboard.writeText("abc");
  expect(execCommand).toHaveBeenCalledWith("copy");
  expect(copied).toBe("abc");
  expect(document.querySelector("textarea")).toBeNull();
});

it("write 取 text/plain", async () => {
  runLoader({ secure: false });
  const item = { getType: vi.fn(async () => new Blob(["# 原文"], { type: "text/plain" })) };
  await navigator.clipboard.write([item as unknown as ClipboardItem]);
  expect(item.getType).toHaveBeenCalledWith("text/plain");
  expect(copied).toBe("# 原文");
});

it("execCommand 返回 false 时 reject NotAllowedError", async () => {
  runLoader({ secure: false });
  execResult = false;
  await expect(navigator.clipboard.writeText("x")).rejects.toMatchObject({ name: "NotAllowedError" });
});

it("安全上下文下不覆盖原有 clipboard", () => {
  const original = { writeText: vi.fn() };
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: original });
  runLoader({ secure: true });
  expect(navigator.clipboard).toBe(original);
});

it("只追加一次 widget 脚本", () => {
  runLoader({ secure: true });
  runLoader({ secure: true });
  const scripts = document.querySelectorAll("#sundocs-widget-script");
  expect(scripts).toHaveLength(1);
  expect((scripts[0] as HTMLScriptElement).getAttribute("src")).toBe("/sun/static/widget/sun-widget.js");
});

import { installSearchIntercept } from "@/search/intercept";

let original: ReturnType<typeof vi.fn<(event: Event) => void>>;

beforeEach(() => {
  document.body.innerHTML = '<div><button id="search-bar-entry"><span id="inner">Search...</span></button></div><input id="other" />';
  original = vi.fn<(event: Event) => void>();
  document.getElementById("search-bar-entry")!.addEventListener("click", original);
});

function ctrlK(target: EventTarget = document.body, opts: KeyboardEventInit = { ctrlKey: true }) {
  const event = new KeyboardEvent("keydown", { key: "k", bubbles: true, cancelable: true, ...opts });
  target.dispatchEvent(event);
  return event;
}

it("点击 Mintlify 搜索按钮被拦截并打开", () => {
  const open = vi.fn();
  const off = installSearchIntercept(open);
  document.getElementById("inner")!.click();
  expect(open).toHaveBeenCalledTimes(1);
  expect(original).not.toHaveBeenCalled();
  off();
});

it("窄屏的移动端搜索按钮同样被拦截", () => {
  const mobile = document.createElement("button");
  mobile.id = "search-bar-entry-mobile";
  mobile.setAttribute("aria-label", "Open search");
  const mobileOriginal = vi.fn();
  mobile.addEventListener("click", mobileOriginal);
  document.body.appendChild(mobile);
  const open = vi.fn();
  const off = installSearchIntercept(open);
  mobile.click();
  expect(open).toHaveBeenCalledTimes(1);
  expect(mobileOriginal).not.toHaveBeenCalled();
  off();
});

it("Ctrl+K 被拦截并打开", () => {
  const open = vi.fn();
  const off = installSearchIntercept(open);
  const event = ctrlK();
  expect(event.defaultPrevented).toBe(true);
  ctrlK(document.getElementById("other")!, { metaKey: true });
  expect(open).toHaveBeenCalledTimes(2);
  ctrlK(document.body, {});
  expect(open).toHaveBeenCalledTimes(2);
  off();
});

it("取消后不再拦截", () => {
  const open = vi.fn();
  installSearchIntercept(open)();
  document.getElementById("inner")!.click();
  ctrlK();
  expect(open).not.toHaveBeenCalled();
  expect(original).toHaveBeenCalledTimes(1);
});

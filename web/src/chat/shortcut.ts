export function isMac(nav: Pick<Navigator, "platform" | "userAgent"> = navigator): boolean {
  return /Mac|iPhone|iPad|iPod/i.test(nav.platform) || /Mac|iPhone|iPad|iPod/i.test(nav.userAgent);
}

export function shortcutLabel(mac: boolean): string {
  return mac ? "⌘I" : "Ctrl I";
}

/** Ctrl+I / ⌘I 切换侧栏；捕获阶段监听，输入框（含 shadow DOM 内）里同样生效。 */
export function installAskShortcut(toggle: () => void): () => void {
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key.toLowerCase() !== "i" || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    toggle();
  };
  window.addEventListener("keydown", onKeyDown, true);
  return () => window.removeEventListener("keydown", onKeyDown, true);
}

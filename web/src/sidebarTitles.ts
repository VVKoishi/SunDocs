const ITEMS = "#sidebar-content a, #sidebar-content button, #sidebar-content .sidebar-group-header";

/** 左侧导航的名称过长时会用省略号截断（样式见 sun-style.css），这里补上悬浮显示的完整名称。 */
export function titleSidebarItems(root: ParentNode = document): void {
  for (const el of root.querySelectorAll<HTMLElement>(ITEMS)) {
    const text = (el.textContent ?? "").trim();
    if (text && el.getAttribute("title") !== text) el.setAttribute("title", text);
  }
}

export function installSidebarTitles(): () => void {
  let scheduled = false;
  const run = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      titleSidebarItems();
    });
  };
  run();
  const observer = new MutationObserver(run);
  observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  return () => observer.disconnect();
}

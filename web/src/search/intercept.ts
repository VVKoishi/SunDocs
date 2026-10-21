import { findSearchButtons } from "@/mintlify";

export function installSearchIntercept(open: (initialQuery?: string) => void): () => void {
  const onClick = (event: MouseEvent) => {
    const target = event.target;
    if (!(target instanceof Node) || !findSearchButtons().some((button) => button.contains(target))) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    open();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    open();
  };
  document.addEventListener("click", onClick, true);
  window.addEventListener("keydown", onKeyDown, true);
  return () => {
    document.removeEventListener("click", onClick, true);
    window.removeEventListener("keydown", onKeyDown, true);
  };
}

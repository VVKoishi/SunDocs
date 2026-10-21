import { isInsideSunDocs } from "@/shadow";

export const MAX_QUOTE = 2000;

export type SelectionQuote = { text: string; rect: DOMRect };

function rangeRect(range: Range): DOMRect {
  if (typeof range.getBoundingClientRect === "function") return range.getBoundingClientRect();
  return { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, toJSON: () => ({}) } as DOMRect;
}

export function selectionQuote(sel: Selection | null, root: Element | null): SelectionQuote | null {
  if (!sel || !root || sel.isCollapsed || sel.rangeCount === 0) return null;
  const range = sel.getRangeAt(0);
  const { startContainer, endContainer } = range;
  if (!root.contains(startContainer) || !root.contains(endContainer)) return null;
  if (isInsideSunDocs(startContainer) || isInsideSunDocs(endContainer)) return null;
  const text = sel.toString().trim();
  if (!text) return null;
  return {
    text: text.length > MAX_QUOTE ? `${text.slice(0, MAX_QUOTE)}…` : text,
    rect: rangeRect(range),
  };
}

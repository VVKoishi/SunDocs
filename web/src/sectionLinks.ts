import { findContentRoot, onRouteChange } from "./mintlify";

/** 标记已包装的节引用，避免重复包一层。 */
export const SECTION_LINK_ATTR = "data-sun-sec";

const SECTION_REF = /§\s*(\d+(?:\.\d+)*)/g;

function headingText(el: HTMLElement): string {
  const copy = el.cloneNode(true) as HTMLElement;
  copy.querySelectorAll("a, button, svg").forEach((node) => node.remove());
  return (copy.textContent ?? "")
    .replace(/[\u200b-\u200d\ufeff]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** 本页标题编号 → 唯一 heading；同号多个时不链。 */
export function buildSectionIndex(root: ParentNode): Map<string, string> {
  const groups = new Map<string, string[]>();
  for (const heading of root.querySelectorAll<HTMLElement>("h2, h3, h4, h5, h6")) {
    if (!heading.id) continue;
    const match = headingText(heading).match(/^(\d+(?:\.\d+)*)\b/);
    if (!match) continue;
    const list = groups.get(match[1]) ?? [];
    list.push(heading.id);
    groups.set(match[1], list);
  }
  const index = new Map<string, string>();
  for (const [number, ids] of groups) {
    if (ids.length === 1) index.set(number, ids[0]);
  }
  return index;
}

function skipParent(el: Element | null): boolean {
  return !!el?.closest(`a, code, pre, kbd, samp, h1, h2, h3, h4, h5, h6, [${SECTION_LINK_ATTR}]`);
}

function wrapTextNode(node: Text, index: Map<string, string>): void {
  const text = node.nodeValue ?? "";
  SECTION_REF.lastIndex = 0;
  if (!SECTION_REF.test(text)) return;
  SECTION_REF.lastIndex = 0;

  const frag = document.createDocumentFragment();
  let last = 0;
  let match: RegExpExecArray | null;
  let linked = false;
  while ((match = SECTION_REF.exec(text))) {
    const number = match[1];
    const id = index.get(number);
    if (!id) continue;
    if (match.index > last) frag.appendChild(document.createTextNode(text.slice(last, match.index)));
    const anchor = document.createElement("a");
    anchor.setAttribute(SECTION_LINK_ATTR, "");
    anchor.href = `#${id}`;
    anchor.textContent = match[0];
    frag.appendChild(anchor);
    last = match.index + match[0].length;
    linked = true;
  }
  if (!linked) return;
  if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
  node.parentNode?.replaceChild(frag, node);
}

/** 扫描正文，把裸 §编号 包成本页标题锚点。 */
export function ensureSectionLinks(root: ParentNode = document): void {
  const content = root.querySelector("#content-area") ?? (root === document ? findContentRoot() : null);
  if (!content) return;

  const index = buildSectionIndex(content);
  if (index.size === 0) return;

  const walker = document.createTreeWalker(content, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  let current: Node | null;
  while ((current = walker.nextNode())) {
    const text = current as Text;
    if (!text.nodeValue || !text.nodeValue.includes("§")) continue;
    if (skipParent(text.parentElement)) continue;
    nodes.push(text);
  }
  for (const node of nodes) wrapTextNode(node, index);
}

export function installSectionLinks(): () => void {
  let scheduled = false;
  const run = () => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      ensureSectionLinks();
    });
  };
  run();
  const offRoute = onRouteChange(run);
  const observer = new MutationObserver(run);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => {
    offRoute();
    observer.disconnect();
  };
}

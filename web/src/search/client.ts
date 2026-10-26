import type { DocSearchHit, DocSearchTransformClient } from "@docsearch/react";

export const SEARCH_API = "/sun/search";
export const SEARCH_LIMIT = 20;

export type SearchHit = { path: string; url: string; title: string; heading: string; snippet: string; score?: number | null };
export type SearchPayload = { hits: SearchHit[]; mode: string; warning: string | null };

const LEVELS = ["lvl0", "lvl1", "lvl2", "lvl3", "lvl4", "lvl5", "lvl6"] as const;

const HTML_ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** 把搜索词包进 <mark>。先按原文切，再转义，避免把标签本身转义掉。 */
export function highlight(raw: string, query: string): string {
  const terms = query
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .sort((a, b) => b.length - a.length);
  if (!terms.length) return escapeHtml(raw);
  const pattern = new RegExp(terms.map(escapeRegExp).join("|"), "gi");
  let html = "";
  let last = 0;
  for (const match of raw.matchAll(pattern)) {
    const index = match.index ?? 0;
    html += escapeHtml(raw.slice(last, index)) + `<mark>${escapeHtml(match[0])}</mark>`;
    last = index + match[0].length;
  }
  return html + escapeHtml(raw.slice(last));
}

function marked(raw: string, query: string) {
  const value = highlight(raw, query);
  return { value, matchLevel: (value.includes("<mark>") ? "partial" : "none") as "partial" | "none", matchedWords: [] };
}

type Hierarchy = DocSearchHit["hierarchy"];
type HighlightHierarchy = DocSearchHit["_highlightResult"]["hierarchy"];

function toHierarchy(levels: string[], map: (text: string) => string): Hierarchy {
  return Object.fromEntries(
    LEVELS.map((lvl, n) => [lvl, levels[n] === undefined ? (n <= 1 ? "" : null) : map(levels[n])]),
  ) as Hierarchy;
}

function toHighlight(levels: string[], query: string): HighlightHierarchy {
  return Object.fromEntries(LEVELS.map((lvl, n) => [lvl, marked(levels[n] ?? "", query)])) as unknown as HighlightHierarchy;
}

/**
 * DocSearch 用 innerHTML 渲染 _snippetResult（最近搜索里退回到 hierarchy / content），
 * 这些字段必须转义；_highlightResult 只用作分组标题的纯文本，保留原文。
 */
function relevanceLabel(score: number | null | undefined, best: number): string | null {
  if (typeof score !== "number" || best <= 0) return null;
  return `相关度 ${Math.round((Math.max(0, score) / best) * 100)}%`;
}

function detailLine(hit: SearchHit, best: number): string {
  const parts: string[] = [];
  const relevance = relevanceLabel(hit.score, best);
  if (relevance) parts.push(relevance);
  if (hit.heading) parts.push(hit.title);
  return parts.join(" · ");
}

export function toAlgoliaHits(payload: SearchPayload, query = ""): DocSearchHit[] {
  const best = Math.max(0, ...payload.hits.map((hit) => (typeof hit.score === "number" ? hit.score : 0)));
  return payload.hits.map((hit, i) => {
    const headings = hit.heading ? hit.heading.split(" > ").filter(Boolean).slice(0, 5) : [];
    // lvl1 的标题行显示章节，下面一行显示正文片段。DocSearch 只在 lvl1 时渲染 content。
    const titleLine = headings.join(" / ") || hit.title;
    const levels = [hit.title, titleLine];
    const hierarchy = toHierarchy(levels, escapeHtml);
    const highlighted = toHighlight(levels, query);
    const extra = detailLine(hit, best);
    const content = extra ? `${escapeHtml(extra)}<br>${highlight(hit.snippet, query)}` : highlight(hit.snippet, query);
    const hashAt = hit.url.indexOf("#");
    return {
      objectID: `${hit.path}#${i}`,
      url: hit.url,
      url_without_anchor: hashAt < 0 ? hit.url : hit.url.slice(0, hashAt),
      anchor: hashAt < 0 ? null : hit.url.slice(hashAt + 1),
      type: "lvl1",
      hierarchy,
      content,
      _highlightResult: { content: marked(hit.snippet, query), hierarchy: highlighted, hierarchy_camel: [highlighted] },
      _snippetResult: { content: { value: content, matchLevel: content.includes("<mark>") ? "partial" : "none", matchedWords: [] }, hierarchy: highlighted, hierarchy_camel: [highlighted] },
    } as DocSearchHit;
  });
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.error === "string") return body.error;
  } catch {
    // 不是 JSON 时退回到 HTTP 状态
  }
  return `搜索请求失败（HTTP ${response.status}）`;
}

export const INDEX_NAME = "sundocs";

type SearchRequest = { indexName?: string; query?: string; params?: { query?: string } };

export function createSearchClient(
  fetchImpl: typeof fetch = (...args) => fetch(...args),
  debounceMs = 0,
): DocSearchTransformClient {
  let generation = 0;

  async function fetchHits(query: string): Promise<DocSearchHit[]> {
    const mine = ++generation;
    if (debounceMs > 0) await new Promise((resolve) => setTimeout(resolve, debounceMs));
    if (mine !== generation) return [];
    const response = await fetchImpl(`${SEARCH_API}?q=${encodeURIComponent(query)}&limit=${SEARCH_LIMIT}`);
    if (mine !== generation) return [];
    if (!response.ok) throw new Error(await errorMessage(response));
    return toAlgoliaHits((await response.json()) as SearchPayload, query);
  }

  async function searchOne(request: SearchRequest) {
    const query = request.query ?? request.params?.query ?? "";
    const ours = (request.indexName ?? INDEX_NAME) === INDEX_NAME;
    const hits = ours && query.trim() ? await fetchHits(query) : [];
    return {
      hits,
      nbHits: hits.length,
      page: 0,
      nbPages: 1,
      hitsPerPage: SEARCH_LIMIT,
      processingTimeMS: 0,
      query,
      params: "",
      exhaustiveNbHits: true,
    };
  }

  return {
    search: (async ({ requests }: { requests: SearchRequest[] }) => {
      return { results: await Promise.all(requests.map(searchOne)) };
    }) as unknown as DocSearchTransformClient["search"],
    addAlgoliaAgent: () => {},
    transporter: { algoliaAgent: { value: "sundocs", add() { return this; } } } as unknown as DocSearchTransformClient["transporter"],
  };
}

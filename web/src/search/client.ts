import type { DocSearchHit, DocSearchTransformClient } from "@docsearch/react";

export const SEARCH_API = "/sun/search";
export const SEARCH_LIMIT = 20;

export type SearchHit = { path: string; url: string; title: string; heading: string; snippet: string };
export type SearchPayload = { hits: SearchHit[]; mode: string; warning: string | null };

const LEVELS = ["lvl0", "lvl1", "lvl2", "lvl3", "lvl4", "lvl5", "lvl6"] as const;

const HTML_ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}

function plain(value: string) {
  return { value, matchLevel: "none" as const, matchedWords: [] };
}

type Hierarchy = DocSearchHit["hierarchy"];
type HighlightHierarchy = DocSearchHit["_highlightResult"]["hierarchy"];

function toHierarchy(levels: string[], map: (text: string) => string): Hierarchy {
  return Object.fromEntries(
    LEVELS.map((lvl, n) => [lvl, levels[n] === undefined ? (n <= 1 ? "" : null) : map(levels[n])]),
  ) as Hierarchy;
}

function toHighlight(hierarchy: Hierarchy): HighlightHierarchy {
  return Object.fromEntries(LEVELS.map((lvl) => [lvl, plain(hierarchy[lvl] ?? "")])) as unknown as HighlightHierarchy;
}

/**
 * DocSearch 用 innerHTML 渲染 _snippetResult（最近搜索里退回到 hierarchy / content），
 * 这些字段必须转义；_highlightResult 只用作分组标题的纯文本，保留原文。
 */
export function toAlgoliaHits(payload: SearchPayload): DocSearchHit[] {
  return payload.hits.map((hit, i) => {
    const headings = hit.heading ? hit.heading.split(" > ").slice(0, 6) : [];
    const levels = [hit.title, ...headings];
    const hierarchy = toHierarchy(levels, escapeHtml);
    const highlighted = toHighlight(toHierarchy(levels, (text) => text));
    const snippeted = toHighlight(hierarchy);
    const content = escapeHtml(hit.snippet);
    const hashAt = hit.url.indexOf("#");
    return {
      objectID: `${hit.path}#${i}`,
      url: hit.url,
      url_without_anchor: hashAt < 0 ? hit.url : hit.url.slice(0, hashAt),
      anchor: hashAt < 0 ? null : hit.url.slice(hashAt + 1),
      type: headings.length ? LEVELS[headings.length] : "lvl0",
      hierarchy,
      content,
      _highlightResult: { content: plain(hit.snippet), hierarchy: highlighted, hierarchy_camel: [highlighted] },
      _snippetResult: { content: plain(content), hierarchy: snippeted, hierarchy_camel: [snippeted] },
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

export function createSearchClient(fetchImpl: typeof fetch = (...args) => fetch(...args)): DocSearchTransformClient {
  async function fetchHits(query: string): Promise<DocSearchHit[]> {
    const response = await fetchImpl(`${SEARCH_API}?q=${encodeURIComponent(query)}&limit=${SEARCH_LIMIT}`);
    if (!response.ok) throw new Error(await errorMessage(response));
    return toAlgoliaHits((await response.json()) as SearchPayload);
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

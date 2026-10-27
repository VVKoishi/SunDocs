import { createSearchClient, toAlgoliaHits, type SearchPayload } from "@/search/client";

const payload: SearchPayload = {
  hits: [
    { path: "guides/start", url: "/guides/start#windows", title: "快速开始", heading: "安装 > Windows", snippet: "运行安装包" },
    { path: "index", url: "/", title: "首页", heading: "", snippet: "欢迎" },
  ],
  mode: "keyword",
  warning: null,
};

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
}

type Results = { results: Array<{ hits: unknown[]; nbHits: number; query: string }> };

function search(client: ReturnType<typeof createSearchClient>, requests: Array<{ indexName: string; query: string }>) {
  return client.search({ requests } as never) as unknown as Promise<Results>;
}

it("toAlgoliaHits 把章节和正文片段分成两行", () => {
  const [hit, top] = toAlgoliaHits(payload);
  expect(hit.objectID).toBe("guides/start#0");
  expect(hit.url).toBe("/guides/start#windows");
  expect(hit.type).toBe("lvl1");
  expect(hit.hierarchy).toMatchObject({ lvl0: "快速开始", lvl1: "Windows", lvl2: null });
  expect(hit.content).toContain("运行安装包");
  expect(hit.content).not.toContain("快速开始");
  expect(hit._snippetResult.content.value).toContain("运行安装包");
  expect(top.objectID).toBe("index#1");
  expect(top.type).toBe("lvl1");
  expect(top.hierarchy.lvl1).toBe("首页");
  expect(top.content).toContain("欢迎");
});

it("toAlgoliaHits 转义会被 DocSearch 当作 HTML 渲染的字段", () => {
  const [hit] = toAlgoliaHits({
    hits: [{ path: "a", url: "/a", title: "Array<T>", heading: "<img src=x onerror=1>", snippet: "x < y & \"z\"" }],
    mode: "keyword",
    warning: null,
  });
  expect(hit.content).toBe("x &lt; y &amp; &quot;z&quot;");
  expect(hit._snippetResult.content.value).toBe("x &lt; y &amp; &quot;z&quot;");
  expect(hit.hierarchy.lvl1).toBe("&lt;img src=x onerror=1&gt;");
  expect(hit._snippetResult.hierarchy.lvl1.value).toBe("&lt;img src=x onerror=1&gt;");
  expect(hit._highlightResult.hierarchy.lvl0.value).toBe("Array&lt;T&gt;");
});

it("高亮搜索词并附上向量相关度", () => {
  const [hit] = toAlgoliaHits(
    {
      hits: [{ path: "a", url: "/a", title: "规则", heading: "落点", snippet: "心愿栏收纳心愿", score: 0.86 }],
      mode: "hybrid",
      warning: null,
    },
    "心愿",
  );
  expect(hit._snippetResult.content.value).toContain("<mark>心愿</mark>栏收纳<mark>心愿</mark>");
  expect(hit._snippetResult.content.value).toContain("相关度 100%");
  expect(hit.hierarchy.lvl1).toBe("落点");
  expect(hit._snippetResult.content.value).not.toContain("规则");
});

it("search 编码中文和特殊字符", async () => {
  const fetchImpl = vi.fn(async () => jsonResponse(payload));
  const client = createSearchClient(fetchImpl as unknown as typeof fetch);
  const result = await search(client, [{ indexName: "sundocs", query: "安装 & 配置" }]);
  expect(fetchImpl).toHaveBeenCalledWith("/sun/search?q=%E5%AE%89%E8%A3%85%20%26%20%E9%85%8D%E7%BD%AE&limit=20");
  const [first] = result.results;
  expect(first.hits).toHaveLength(2);
  expect(first.nbHits).toBe(2);
  expect(first.query).toBe("安装 & 配置");
});

it("search 不请求任何非同源地址", async () => {
  const urls: string[] = [];
  const fetchImpl = vi.fn(async (url: string) => {
    urls.push(url);
    return jsonResponse(payload);
  });
  const client = createSearchClient(fetchImpl as unknown as typeof fetch);
  await search(client, [
    { indexName: "sundocs", query: "a" },
    { indexName: "sundocs", query: "b" },
  ]);
  client.addAlgoliaAgent("x");
  expect(urls).toHaveLength(2);
  for (const url of urls) expect(url.startsWith("/sun/")).toBe(true);
});

it("空查询和其他索引不发请求", async () => {
  const fetchImpl = vi.fn(async () => jsonResponse(payload));
  const client = createSearchClient(fetchImpl as unknown as typeof fetch);
  const result = await search(client, [
    { indexName: "sundocs", query: "  " },
    { indexName: "algolia_ask_ai_suggested_questions", query: "安装" },
  ]);
  expect(fetchImpl).not.toHaveBeenCalled();
  expect(result.results.map((r) => r.hits.length)).toEqual([0, 0]);
});

it("search 请求失败时 reject", async () => {
  const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ error: "搜索暂不可用：x" }), { status: 503 }));
  const client = createSearchClient(fetchImpl as unknown as typeof fetch);
  await expect(search(client, [{ indexName: "sundocs", query: "a" }])).rejects.toThrow("搜索暂不可用：x");
});

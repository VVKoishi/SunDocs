# AI 服务（ai_services）

`ai_services` 是 SunDocs 中所有「模型相关能力」的落地点：它一方面把站点本地索引与只读文档视图包装成可被大模型使用的上下文（检索资料、工具调用），另一方面把 OpenAI 兼容的模型网关调用统一收敛到同一个 HTTP 客户端，并把同一份只读视图通过 MCP 协议暴露给 Cursor / Claude Code 这类外部客户端。整个模块**不写入任何文档、不执行任何命令**，只做检索、列出与读取。

本页覆盖三个核心文件：

| 文件 | 关键组件 | 职责 |
| --- | --- | --- |
| `sundocs/llm.py` | `LLMClient`、`LLMError` | 统一的 OpenAI 兼容客户端：嵌入、重排、非流式补全、流式对话（含工具调用与 usage） |
| `sundocs/chat.py` | `_label`（以及 `answer_stream`、`collect_hits`、`build_messages`、`execute_tool`、`search_payload`、`parse_suggestions` 等） | 问答编排：资料组装 → 提示词构造 → SSE 流式输出 → 只读工具循环 → 来源编号与建议问题 |
| `sundocs/mcp_server.py` | `_knowledge`（以及 `build_mcp`、`read_doc`、`list_docs`、`search_docs`） | 只读 MCP 服务：`search` / `list_files` / `read` 三个工具 |

相关页面：配置项来源见 [core_runtime_configuration](../core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)；`Index`、`KnowledgeBase`、`DocSet` 的实现见 [docs_processing](../core_engine_and_document_processing/docs_processing.md)；HTTP 路由、Caddy 反向代理与静态资源见 [web_publishing](web_publishing.md)；进程与运行装配见 [core_runtime](../core_engine_and_document_processing/core_runtime.md)。

## 模块定位与边界

- **对浏览器**：`POST /sun/chat/api` 返回 `text/event-stream`；`GET /sun/search`、`GET /sun/suggest`、`GET /sun/docs` 提供搜索、建议问题与文档候选列表。
- **对外部 AI 客户端**：`/mcp` 提供 Streamable HTTP 形态的 MCP 端点，只有三个只读工具。
- **对内**：为 `Index` 提供嵌入与重排能力（构造 `LLMClient` 后注入 `Index`），链路细节见 [docs_processing](../core_engine_and_document_processing/docs_processing.md)。

模型侧的三种能力（对话 / 嵌入 / 重排）**共用同一个 `LLMClient` 类**，但实例是分开构造的，配置上也各自独立：嵌入与重排的地址与 Key 留空时会回落到对话配置，未配置嵌入则退化为纯关键词检索。

## 架构与依赖

```mermaid
flowchart LR
    subgraph clients["调用方"]
        WIDGET["页面组件 / sun/chat 页面<br/>（浏览器）"]
        MCPCLIENT["MCP 客户端<br/>Cursor / Claude Code / Codex"]
    end

    subgraph web["HTTP 层（sundocs/web.py）"]
        ROUTES["create_app 路由<br/>/sun/chat/api、/sun/search、/sun/suggest、/sun/docs、/mcp"]
    end

    subgraph ai["ai_services"]
        CHAT["chat.py<br/>answer_stream / collect_hits / execute_tool"]
        MCP["mcp_server.py<br/>build_mcp / _knowledge"]
        LLM["llm.py<br/>LLMClient / LLMError"]
    end

    subgraph core["core_engine_and_document_processing"]
        IDX["Index（关键词 + 向量 + 重排）"]
        KB["KnowledgeBase（只读文件视图）"]
        CFG["Settings（配置与开关）"]
        STORE["StateStore（published_revision）"]
    end

    GW["OpenAI 兼容模型网关<br/>chat/completions、embeddings、rerank"]

    WIDGET -->|SSE| ROUTES
    MCPCLIENT -->|Streamable HTTP| ROUTES
    ROUTES --> CHAT
    ROUTES -->|Mount| MCP
    CHAT --> IDX
    CHAT --> KB
    CHAT --> LLM
    MCP --> IDX
    MCP --> KB
    MCP --> STORE
    IDX -->|embed / rerank| LLM
    LLM --> GW
    CFG -.->|"llm、embedding、rerank 配置"| ROUTES
```

### 代码级依赖

```mermaid
flowchart TD
    CHATMOD["sundocs/chat.py"] --> LLMMOD["sundocs/llm.py"]
    CHATMOD --> INDEXMOD["sundocs/index.py<br/>SearchHit / query_terms"]
    CHATMOD --> KNMOD["sundocs/knowledge.py<br/>KnowledgeBase / MAX_LIST"]
    MCPMOD["sundocs/mcp_server.py"] --> KNMOD
    MCPMOD --> INDEXMOD
    MCPMOD --> FASTMC["mcp.server.fastmcp.FastMCP"]
    LLMMOD --> HTTPX["httpx.Client"]
    INDEXMOD --> LLMMOD
    WEBMOD["sundocs/web.py"] --> CHATMOD
    CLIMOD["sundocs/cli.py"] --> LLMMOD
    CLIMOD --> MCPMOD
```

第三方依赖（见 `pyproject.toml`）：`httpx>=0.27,<1`（模型网关）、`mcp>=1.13,<2`（FastMCP 与 Streamable HTTP）、`anyio>=4`（把阻塞调用卸载到线程）、`numpy>=1.26`（`Index` 内的向量运算，间接依赖）。

## 模型客户端：`LLMClient`

`LLMClient` 是模块里唯一直接出网的组件，封装了 OpenAI 兼容协议下的三类端点。

### 构造与端点

```python
LLMClient(base_url, api_key, transport=None, timeout=120.0, embedding_blocks=False)
```

| 参数 | 说明 |
| --- | --- |
| `base_url` | 网关地址，构造时 `rstrip("/")` 并作为 `httpx.Client` 的 base，`/` 前缀由客户端补 |
| `api_key` | 非空时加 `Authorization: Bearer <key>`；为空则不带该头（允许免鉴权的本地网关） |
| `transport` | 注入 `httpx.BaseTransport`，用于测试时替换真实网络 |
| `timeout` | 默认 120 秒（流式对话同样受此约束） |
| `embedding_blocks` | `EMBEDDING_INPUT_FORMAT=blocks` 时，`input` 用 `[{"type":"text","text":...}]` 而不是字符串数组（部分网关要求） |

| 方法 | 端点 | 返回 | 说明 |
| --- | --- | --- | --- |
| `embed(model, texts)` | `POST embeddings` | `list[list[float]]` | 空输入直接返回 `[]`；按 `index` 排序后**校验条数、维度一致、元素为数值**，不合格抛 `LLMError` |
| `rerank(model, query, documents)` | `POST rerank` | `list[int]` | 按 `relevance_score`（缺失时取 `score`）降序返回原文档下标；越界下标被丢弃 |
| `complete(model, messages)` | `POST chat/completions`（`stream=False`） | `str` | 供 `/sun/suggest` 生成建议问题 |
| `chat_events(model, messages, tools, reasoning)` | `POST chat/completions`（`stream=True`） | 迭代 `(kind, value)` | 问答主链路：增量文本、usage、工具调用 |
| `chat_stream(model, messages)` | `POST chat/completions`（`stream=True`） | 迭代 `str` | 纯文本流，不含工具与 usage |

### 流式事件契约（`chat_events`）

请求体固定带 `stream_options={"include_usage": True}`；`tools` 非空时附加 `tools`；`reasoning` 非空时由 `thinking_payload` 合并思考参数。

产出顺序与形态：

1. `("text", "增量字符串")` —— 每个 `delta.content` 一次。
2. `("usage", {...})` —— 出现过 `usage` 块时**在流结束后**产出一次，包含 `model`、`prompt_tokens`、`completion_tokens`、`total_tokens`；`model` 取响应里实际回报的模型名（回落到请求的模型）。
3. `("tool_calls", [{"id", "name", "arguments"}])` —— 按 `index` 槽位聚合分片后，**在流结束后**一次性产出；`arguments` 是各分片拼接出的原始 JSON 字符串，由调用方解析。

解析容错：非 `data:` 开头的行直接跳过；`data: [DONE]` 结束；单个 JSON 块解析失败也跳过（不中断整条流）。

### 思考等级

`thinking_payload(level)` 生成 DeepSeek 兼容的思考参数：`off` → `{"thinking": {"type": "disabled"}}`，其余 → `{"thinking": {"type": "enabled"}, "reasoning_effort": level}`。取值合法性由 `Settings` 加载期校验（`_reasoning`），非法值抛 `ConfigError`，因此运行期只会收到 `off/low/medium/high`。

### 错误模型

所有失败统一抛 `LLMError`（`RuntimeError` 子类），消息面向用户可读：

| 场景 | 消息形态 |
| --- | --- |
| 无法建立连接 / 传输层错误 | `无法连接模型接口 <base>：<异常>` |
| HTTP 状态码 ≥ 400 | `模型接口 <path> 返回 <code>：<响应前 300 字>` |
| 响应体不是 JSON | `模型接口 <path> 返回的不是 JSON：<响应前 200 字>` |
| 结构不符（缺 `data`/`choices`/`content` 等） | `模型接口返回格式不符：<path> <响应前 200 字>` |
| 嵌入条数或维度不一致 | `嵌入接口返回 N 条向量，期望 M 条` / 格式不符 |

`Index` 在同步与检索时会捕获 `LLMError` 并降级（跳过该文档或退回关键词检索），因此模型网关短暂不可用不会让同步整体失败，详见 [docs_processing](../core_engine_and_document_processing/docs_processing.md)。

## 问答编排（`chat.py`）

### 编排常量

| 常量 | 值 | 作用 |
| --- | --- | --- |
| `RETRIEVE` | 6 | 每轮检索取回的片段数 |
| `PAGE_CHUNKS` | 2 | 当前页面补入的片段数 |
| `REF_CHUNKS` | 12 | 用户显式引用的每篇文档最多取多少片段 |
| `MAX_REFS` | 5 | 生效的引用文档上限 |
| `MAX_HISTORY` | 6 | 保留的历史轮数（乘 2 得到消息条数） |
| `MAX_TOOL_ROUNDS` | 6 | 允许模型连续调用工具的最大轮数 |
| `MAX_QUOTE` | 2000 | 引用选中文本的截断长度 |
| `SEARCH_LIMIT` / `MAX_SEARCH_QUERY` | 20 / 200 | `/sun/search` 默认条数与查询截断长度 |
| `MAX_LIST`（来自 `knowledge.py`） | 200 | `list_files` 返回上限 |
| `SNIPPET_CHARS` | 240 | 搜索结果的摘要长度 |
| `SUGGEST_COUNT` / `SUGGEST_TEXT_CHARS` / `SUGGEST_MAX_LENGTH` | 3 / 6000 / 60 | 建议问题的条数、送审正文长度、单条问题长度上限 |

### 资料组装：`collect_hits`

资料的顺序是**用户特意引用的文档 → 当前页面 → 检索结果**，按 `chunk_id` 去重：

```mermaid
flowchart LR
    Q["question"] --> SR["index.search(question, RETRIEVE, per_document=2)"]
    REFS["ref_paths（去重后最多 5 篇）"] --> P1["index.page_chunks(path, 12)"]
    PAGE["page_path（当前页）"] --> P2["index.page_chunks(path, 2)"]
    P1 --> MERGE["按 chunk_id 去重"]
    P2 --> MERGE
    SR --> MERGE
    MERGE --> OUT["hits（顺序即引用编号顺序）"]
    SR --> WARN["warning（向量/重排降级提示）"]
```

这个顺序直接决定回答里 `[编号]` 的含义：编号即 `hits` 的下标加一；工具读取到的新文档从 `len(hits) + 1` 继续编号。

### `_label`：片段在提示词中的标识

```python
def _label(hit: SearchHit) -> str:
    return f"{hit.title} > {hit.heading}" if hit.heading else hit.title
```

`_label` 把片段压成「页面标题 > 小节标题」的单行标签，用在 `build_messages` 的每条资料头 `[n] <label>（<path>）` 上。要点：

- **小节缺失时退化为纯标题**，不会输出孤零零的 `">"`，因此首页类无标题片段也能得到干净的标签。
- 标签同时服务于**引用可读性**与**来源列表展示**：前端用同号条目渲染角标悬浮标题，因此标签必须与 `path` 一起给出，模型才知道「哪一段来自哪个页面」。
- 标签内容已经包含 `title`，模型引用时通常只需 `[n]`，不必复述路径。

配套的两个文本处理函数：`_snippet` 用搜索词在展平后的正文中定位并截取窗口（前后加 `…`），让 `/sun/search` 的结果能看出命中在哪；`_truncate` 用于引用文本按 `MAX_QUOTE` 截断。

### 提示词构造：`build_messages`

固定三段式：

1. `system`：`SYSTEM_PROMPT`（只依据资料作答、句末用 `[编号]` 标注来源、无答案时回答「文档中没有相关内容」、简体中文）。当 `with_tools=True`（即存在只读文件视图）时追加 `TOOL_PROMPT`，说明 `list_files` / `read_file` 的只读边界与引用方式。
2. `history`：只保留 `role` 为 `user` / `assistant` 且 `content` 是字符串的条目，取最后 `MAX_HISTORY * 2` 条；其它角色（例如客户端塞进来的 `system`）被丢弃，避免越权改写系统提示。
3. `user`：`资料：` + 逐条 `[n] 标签（路径）\n正文`（无资料时写「（没有检索到资料）」），可选「用户特意引用了这些文档：《…》」，可选「用户引用了页面中的这段内容：…」，最后 `问题：<question>`。

### 流式回答：`answer_stream`

```mermaid
sequenceDiagram
    participant U as 浏览器
    participant W as web.chat_api
    participant C as chat.answer_stream
    participant I as Index
    participant K as KnowledgeBase
    participant L as LLMClient
    participant G as 模型网关

    U->>W: POST /sun/chat/api（question、history、page、quote、refs、channel）
    W->>W: 校验 chat_configured 与 JSON 请求体
    W->>I: prepare()：collect_hits + list_documents（引用标题）
    W->>K: 已发布才构造 KnowledgeBase（只读）
    I-->>W: hits、warning
    W->>C: answer_stream(client, model, question, history, hits, warning, quote, files, reasoning)
    C-->>U: event: sources（基础来源 + warning）
    loop 最多 MAX_TOOL_ROUNDS + 1 轮
        C->>L: chat_events(model, messages, tools, reasoning)
        L->>G: POST chat/completions（stream=true）
        G-->>L: data: 增量块
        L-->>C: ("text", 片段) / ("usage", …) / ("tool_calls", …)
        C-->>U: event: delta（逐段）
        opt 模型请求工具且本轮仍允许
            C->>K: execute_tool → list_files / read_file
            C-->>U: event: tool
            C-->>U: event: sources（新增工具读取的来源）
        end
    end
    C-->>U: event: usage（model、tokens、seconds）
    C-->>U: event: done
```

关键行为：

- **来源先行**：函数第一件事就是把 `sources_payload(hits)` 与检索警告推给前端，用户不必等回答就能看到候选来源。
- **最后一轮不给工具**：`use_tools = files is not None and round_no < MAX_TOOL_ROUNDS`，第 7 轮强制模型直接作答，避免无限工具循环；模型即使在这一轮返回 `tool_calls` 也会 `break`。
- **工具调用回填**：模型请求工具时，把 assistant 的 `tool_calls` 消息与逐条 `role: "tool"` 结果追加到消息列表后进入下一轮；工具参数 JSON 解析失败时以 `args=None` 进入 `execute_tool`，由后者返回「参数必须是 JSON 对象」的错误，不让异常冒泡。
- **引用编号延续**：工具读到的文档进入 `cited` 列表（去重、保持首次出现顺序），编号从 `len(hits) + 1` 开始，并把 `citation` 字段塞进工具结果里告诉模型该用哪个编号。
- **usage 累加**：多轮工具调用产生的 token 逐轮累加，`model` 取最后一次回报；`seconds` 是 `clock() - started`，`started` 由 `web.chat_api` 在请求入口传入，因此耗时包含检索与全部工具轮次。
- **异常收敛**：`LLMError` 转成 `event: error` 并结束（不会再发 `usage` / `done`），前端据此判定「中断，未保存历史」；其它异常记 `log.exception` 后以 `问答出错：<类型>: <消息>` 下发。

### 工具白名单：`execute_tool`

只有两个只读工具，参数与返回都是 JSON 文本：

| 工具 | 参数 | 行为 |
| --- | --- | --- |
| `list_files` | `prefix`（含知识库前缀的路径前缀，省略列出全部）、`limit`（默认 `MAX_LIST`） | 调 `KnowledgeBase.list_files`，按路径排序返回 `files` / `total` / `truncated` |
| `read_file` | `path`（`list_files` 返回的路径）、`offset`（字符偏移，长文分页） | 调 `KnowledgeBase.read_file`；文档类文件额外回填 `title` 与 `citation` 编号 |
| 其它任意名字 | — | `{"error": "不支持这个操作：只能使用 list_files 和 read_file（只读，且只限知识库目录内）"}` |

`files` 为 `None`（尚未发布）时不会提供工具，`TOOL_PROMPT` 也不会进系统提示——模型只能依据检索资料作答。目录越界、二进制文件、路径不存在等情况的处理统一由 `KnowledgeBase` 决定（见 [docs_processing](../core_engine_and_document_processing/docs_processing.md)）。

### 搜索结果与来源载荷

- `search_payload(index, query, limit)`：查询去空白后截断到 `MAX_SEARCH_QUERY`；空查询返回 `{"hits": [], "mode": "keyword", "warning": None}`；否则用 `per_document=2` 检索，把 `limit` 夹到 `1..50`，每条结果输出 `path`、`url`（`site_url`）、`title`、`heading`、`snippet`（`_snippet` 生成）、`score`，并带上 `mode` 与降级 `warning`。
- `site_url(path)`：去掉扩展名，`index` → `/`，`…/index` → 目录地址，其余加前导 `/`；因此索引里的路径（含知识库前缀）与站点 URL 一一对应。
- `sources_payload(hits)`：`n` 从 1 起，输出 `title` / `heading` / `path` / `url`，与回答里的 `[n]` 和前端来源列表共用同一编号体系。
- `_tool_sources(files, cited, first_number)`：把工具读过的文档补齐为同样的来源结构（`heading` 为空），标题取 `read_file` 返回的 `title`，失败时回落到路径。

### SSE 传输格式

`sse(event, data)` 生成 `event: <name>\ndata: <JSON>\n\n`（`ensure_ascii=False`，中文不转义）。事件集合：

| 事件 | 载荷 | 时机 |
| --- | --- | --- |
| `sources` | `{"sources": [...], "warning": str \| null}` | 开始一次；工具读取到新文档时再发一次（基础来源 + 新来源） |
| `delta` | `{"text": "片段"}` | 每个模型增量 |
| `tool` | `{"calls": [{"name": "..."}]}` | 一轮工具调用执行完毕 |
| `usage` | `{"model", "prompt_tokens", "completion_tokens", "total_tokens", "seconds"}` | 回答结束前一次 |
| `error` | `{"message": "..."}` | 失败即终止（其后不再有 `usage` / `done`） |
| `done` | `{}` | 正常结束的终止信号 |

前端解析约定见 `sundocs/static/chat.html`：以空行切分事件块，`delta` 累加、`sources` 覆盖、`error` 记失败、`done` 记完成，未收到 `done` 视为中断且不入历史。页面侧栏（`web/` 构建产物）额外使用 `usage` 渲染「模型 / token / 耗时」行。

### 建议问题

`/sun/suggest` 的模型侧逻辑全在 `chat.py`：

- `build_suggest_messages(title, text)`：正文截断到 `SUGGEST_TEXT_CHARS`，系统提示要求「与文档正文同语言、3 个完整问句、不超过 30 字、只输出 JSON 字符串数组」。
- `parse_suggestions(raw)`：先按 `\[.*\]`（DOTALL）找 JSON 数组；解析失败或无匹配时按行回退；每条去掉 `- * • 1. 1) 1、` 之类前缀与包裹引号，去重、丢弃超过 `SUGGEST_MAX_LENGTH` 的条目，最多取 `SUGGEST_COUNT` 条。
- 缓存与降级在 `web.py`：按 `(published_revision, path)` 缓存，最多 200 条（超出时按插入顺序淘汰）；`chat_client` 缺失、未配置对话或页面不存在时一律返回空列表，`LLMError` 时返回空列表并附 `error` 字段。

## 只读 MCP 服务

```mermaid
flowchart LR
    EXT["MCP 客户端"] -->|"POST /mcp（Streamable HTTP）"| CADDY["Caddy：/mcp* 反代，flush_interval -1"]
    CADDY --> APP["Starlette：Mount('/', mcp.streamable_http_app())"]
    APP --> TOOLS["FastMCP 工具层<br/>search / list_files / read"]
    TOOLS -->|anyio.to_thread.run_sync| FN["_knowledge / read_doc / list_docs / search_docs"]
    FN --> KB2["KnowledgeBase（已发布目录的只读视图）"]
    FN --> IDX2["Index.search"]
```

### 服务构造：`build_mcp`

```python
FastMCP("sundocs", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
```

- **无状态 + JSON 响应**：适配 `Mount` 到既有 Starlette 应用（不引入额外的会话状态），响应为普通 JSON 而非 SSE，便于网关与客户端解析。
- **关闭 DNS rebinding 防护**：站点以局域网 IP 访问，Host 头不是 `localhost`，FastMCP 默认的 Host 校验会拒绝这类请求，因此显式关闭；这一取舍的安全前提是站点只在内网、且所有工具只读。
- 三个工具都是 `async def`，内部用 `anyio.to_thread.run_sync` 把同步的 sqlite / 文件访问卸载到线程，避免阻塞事件循环。
- 生命周期由 `web.create_app` 的 `lifespan` 负责 `mcp.session_manager.run()`。

### 工具表

| 工具 | 参数 | 底层实现 | 说明 |
| --- | --- | --- | --- |
| `search` | `query`、`limit=8` | `index.search(query, limit, per_document=2)` | 返回 `mode`、`results`（`title`/`path`/`heading`/`snippet`）与可选 `warning`；摘要截断 `SNIPPET_CHARS=500` |
| `list_files` | `prefix=""`、`limit=200` | `list_docs` → `KnowledgeBase.list_files` | 未发布时返回 `{"files": [], "total": 0, "truncated": false}` |
| `read` | `path`、`offset=0` | `read_doc` → `KnowledgeBase.read_file` | 长文按 `offset` 分页；二进制文件返回「只能列出，不能读取内容」；其余失败统一 `not_found` |

### `_knowledge`：发布门控

```python
def _knowledge(store, root) -> KnowledgeBase | None:
    if not store.load().published_revision:
        return None
    return KnowledgeBase(root)
```

- **每次调用都新建** `KnowledgeBase`，让它重新扫描 `snapshot_dir`；代价是一次目录遍历，收益是同步发布后无需重启 MCP 端点即可读到新文件。
- **以「是否已发布」为开关**：`published_revision` 为空说明还没有成功发布过一版，此时不暴露任何文件内容（`list_files` 空、`read` 为 `not_found`），避免把半成品目录暴露给外部客户端。
- `read_doc` 对错误做收敛：只有当结果里的 `error` **不是**二进制提示时才改写成 `{"error": "not_found"}`，从而既隐藏目录外的存在性，又保留「这是图片，读不了」这类有用信息。
- 注意 `search_docs` 直接使用 `Index`，不经过 `_knowledge`，因此索引已建好但尚未发布时搜索仍可返回结果。

## 对外接口契约

### HTTP 端点

| 方法 | 路径 | 处理 | 说明 |
| --- | --- | --- | --- |
| `POST` | `/sun/chat/api` | `chat_api` | 问答主入口，`text/event-stream`；响应头 `Cache-Control: no-cache`、`X-Accel-Buffering: no` |
| `GET` | `/sun/chat` | `chat_page` | 独立问答页（`static/chat.html`） |
| `GET` | `/sun/search` | `search_payload` | `q`、`limit`（默认 `SEARCH_LIMIT`）；异常时 `503 {"error": "搜索暂不可用：…"}` |
| `GET` | `/sun/suggest` | `make_suggestions` | `path` 为站内路径；返回 `{"suggestions": [...]}`，可能附 `error` |
| `GET` | `/sun/docs` | `index.list_documents` | 引用候选列表，`q` 截断 100 字符，附 `url` |
| `*` | `/mcp` | MCP Streamable HTTP | 三个只读工具 |

### `POST /sun/chat/api` 请求体

| 字段 | 类型 | 处理 |
| --- | --- | --- |
| `question` | string | 必填，`strip()` 后为空返回 `400 {"error": "问题不能为空"}` |
| `history` | array | 非数组按 `[]` 处理；`build_messages` 再做角色与条数过滤 |
| `page` | string | 站内路径；能解析到已发布文档时把它作为「当前页」补 2 个片段 |
| `quote` | string | 用户选中的正文；超过 `MAX_QUOTE` 截断，空白内容不注入 |
| `refs` | string[] | 站内路径列表；最多解析 20 个、最终生效 `MAX_REFS=5` 篇，每篇取 12 个片段，标题取自 `index.list_documents(limit=200)` |
| `channel` | string | `search` 用 `llm_search_reasoning`（默认 `off`），其余用 `llm_assistant_reasoning`（默认 `high`） |

### 状态码与错误

| 情形 | 响应 |
| --- | --- |
| 未配置对话能力 | `503 {"error": "问答未配置：sundocs.env 缺少 LLM_API_BASE、LLM_API_KEY、LLM_MODEL"}`（只列出缺失项） |
| 请求体不是 JSON | `400 {"error": "请求体不是 JSON"}` |
| 问题为空 | `400 {"error": "问题不能为空"}` |
| 模型网关失败 | `200` + `event: error`（SSE 已开始，无法再用 HTTP 状态表达） |
| 搜索内部异常 | `503 {"error": "搜索暂不可用：…"}` |

## 配置项

全部来自 `sundocs.env`（也接受同名环境变量），经 `Settings` 注入：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `LLM_API_BASE` / `LLM_API_KEY` / `LLM_MODEL` | 空 | 对话网关；三者齐全即 `chat_configured=True` |
| `LLM_SEARCH_REASONING` | `off` | `channel=search` 的思考等级（搜索框触发的提问默认不思考） |
| `LLM_ASSISTANT_REASONING` | `high` | 页面助手 / 独立问答页的思考等级 |
| `EMBEDDING_API_BASE` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` | 空 / 回落对话 | 向量检索；只有模型必填，`embedding_configured` 由地址 + 模型判定 |
| `EMBEDDING_INPUT_FORMAT` | `text` | `text` 或 `blocks`，映射到 `LLMClient(embedding_blocks=...)` |
| `RERANK_ENABLED` / `RERANK_API_BASE` / `RERANK_API_KEY` / `RERANK_MODEL` | `false` / 回落对话 | 重排；`rerank_configured` 需要开关 + 地址 + 模型 |

配置加载与校验细节（非法思考等级抛 `ConfigError`、布尔开关取值等）见 [core_runtime_configuration](../core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)；`LLMClient` 实例在 `build_runtime` 中按「对话 / 嵌入 / 重排」三次构造并分别注入，见 [core_runtime_process_supervision](../core_engine_and_document_processing/core_runtime/core_runtime_process_supervision.md) 与 [core_runtime](../core_engine_and_document_processing/core_runtime.md)。

## 安全边界

- **只读**：模块内没有任何写文件、删文件、执行命令的能力；`KnowledgeBase` 的清单在打开时从已发布目录扫出，绝对路径、盘符、UNC、`..`、`.git`、目录外符号链接一律读不到，且统一返回同一条错误，不透露目录外信息。
- **工具白名单**：`execute_tool` 对未声明的工具名只回「不支持」，模型无法借工具名扩权；MCP 端点同样只暴露 `search` / `list_files` / `read`。
- **发布门控**：未发布（`published_revision` 为空）时不构造 `KnowledgeBase`，问答退化为「仅检索资料」，MCP 的文件类工具返回空 / `not_found`。
- **提示词隔离**：客户端传入的 `history` 只接受 `user` / `assistant` 角色，系统提示由服务端固定拼装，无法被前端覆盖。
- **网络面**：`/sun/sync` 在 Caddy 层对局域网直接 `respond 403` 并且只接受本机调用；`/sun/*` 与 `/mcp*` 才被反代到内部端口，链路见 [web_publishing](web_publishing.md)。

## 降级行为一览

| 场景 | 表现 |
| --- | --- |
| 未配置对话 | `/sun/chat/api` 返回 503 并指出缺失变量；`/sun/suggest` 返回空列表；`/sun/search` 与 MCP 不受影响 |
| 未配置嵌入 | 检索为纯关键词（`mode="keyword"`），问答仍能取到资料 |
| 查询向量生成失败 / 维度不一致 | `warning` 随 `sources` 事件下发，本次退回关键词检索 |
| 重排失败 | `warning` 提示「重排失败，保持融合顺序」，回答继续生成 |
| 模型网关不可达 / 非 2xx / 返回结构不符 | `event: error`，前端提示失败且不写入历史 |
| 尚未发布过站点 | 不提供工具、MCP 文件工具返回空或 `not_found` |
| 工具名或参数非法 | 工具结果里带 `error`，模型继续作答（不会中断流） |

## 故障排查

| 现象 | 排查方向 |
| --- | --- |
| 问答页提示「问答未配置」 | 检查 `sundocs.env` 的 `LLM_API_BASE`/`LLM_API_KEY`/`LLM_MODEL`，以及 `/sun/health` 的 `chat_configured` |
| 回答里没有 `[编号]` 或来源为空 | 确认索引已同步（`/sun/health` 的 `index` 与 `published_revision`）、问题与文档用词是否接近 |
| 回答内容与最新文档不一致 | 尚未到更新时间或未执行 `sundocs sync`；`KnowledgeBase` 只读已发布的 `snapshot` 目录 |
| 搜索总停在关键词模式 | `EMBEDDING_MODEL` 是否填写；嵌入接口是否报错（`warning` 会直接显示） |
| 工具调用频繁但无结论 | 检查 `MAX_TOOL_ROUNDS` 行为：第 7 轮强制作答；若症状持续，检查 `list_files` 前缀是否为含知识库前缀的路径 |
| MCP 客户端连不上 | 确认走 `/mcp`（不是 `/sun/mcp`），Caddy 是否正常反代、`mcp.session_manager` 是否随 lifespan 启动 |

## 测试

`tests/test_chat.py` 覆盖 `site_url`、`build_messages` 的编号与历史截断、`collect_hits` 的资料顺序等纯逻辑；`pytest` 默认以 `-m "not live"` 排除需要真实模型网关的用例（`live` 标记），因此上述断言不依赖网络。`LLMClient` 的 `transport` 参数便于注入 `httpx.MockTransport` 做端点级测试。

# 外部接口与集成（external_interfaces_and_integrations）

本模块是 SunDocs 与「外部世界」之间的唯一接口层：它决定文档以什么形态被访问、被问答、被检索，以及被镜像到第三方平台。核心运行时负责同步、索引与发布，`external_interfaces_and_integrations` 则把运行时的产物包装成三类对外能力——局域网文档站点（HTTP + 短链 + MCP 端点）、模型驱动的问答与搜索、以及飞书知识空间的增量镜像。

模块整体遵循两条原则：**对外只读**（问答、搜索与 MCP 工具不写入任何文档，发布改写只发生在 `data/publish` 副本上），以及**单一出网点**（只有 `LLMClient` 访问模型网关、只有 `FeishuClient` 访问飞书开放平台，便于注入 transport 做离线测试）。

## 架构总览

```mermaid
flowchart TB
    subgraph core["core_engine_and_document_processing"]
        ENG["Engine / Scheduler"]
        SNAP["Snapshot / DocSet"]
        IDX["Index（关键词 + 向量 + 重排）"]
        CFG["Settings（sundocs.env）"]
    end

    subgraph ext["external_interfaces_and_integrations"]
        WEB["web_publishing<br/>发布流水线 + Caddy + Starlette"]
        AI["ai_services<br/>LLMClient / chat / mcp_server"]
        FS["feishu_integration<br/>FeishuClient / sync_feishu / self_check"]
    end

    BROWSER["浏览器<br/>（局域网用户）"]
    MCPC["MCP 客户端<br/>Cursor / Claude Code"]
    GW["OpenAI 兼容模型网关<br/>chat / embeddings / rerank"]
    FEISHU["飞书开放平台<br/>wiki/v2 + docx/v1"]

    BROWSER -->|"http://主机:site_port"| WEB
    MCPC -->|"/mcp（Streamable HTTP）"| WEB
    ENG --> WEB
    SNAP --> WEB
    IDX --> AI
    CFG -.->|"端口、LLM、飞书配置"| WEB
    CFG -.-> AI
    CFG -.-> FS
    WEB -->|"路由挂载与 SSE 包装"| AI
    AI --> GW
    ENG -->|"每轮同步调用"| FS
    FS --> FEISHU
```

`web_publishing` 是请求入口：它把文档目录整理成 Mintlify 可渲染的站点，并用 Caddy 把「文档页面、SunDocs HTTP 接口、MCP 端点、分享短链」收敛到 `site_port` 一个端口上。`ai_services` 是这些路由背后的实现层，由 `create_app` 挂载；`feishu_integration` 则完全不走 HTTP，它由 `Engine.run()` 在同步轮次中调用，结果通过 `RunResult` 回流到调度器。

## 请求入口的分流

```mermaid
flowchart LR
    REQ["请求 http://主机:site_port"] --> SYNC{"/sun/sync*"}
    SYNC -- 是 --> DENY["respond 403<br/>同步只能由本机触发"]
    SYNC -- 否 --> EXT{"/sun/* 或 /mcp* 或 /s/*"}
    EXT -- 是 --> APP["Starlette<br/>127.0.0.1:internal_port"]
    EXT -- 否 --> MD{"以 .md 结尾"}
    MD -- 是 --> RAW["rewrite 为 /sun/raw/… 后反代"]
    MD -- 否 --> MINT["mint dev<br/>[::1]:mint_port"]
    RAW --> APP
    APP --> CHAT["/sun/chat/api → ai_services 的 SSE 流"]
    APP --> TOOLS["Mount '/', MCP 只读工具"]
    APP --> SHARE["/sun/share、/s/{code} 短链"]
```

`/sun/*` 与 `/mcp*` 的代理都带 `flush_interval -1`，保证流式回答不被缓冲；形如 `/<页面>.md` 的路径被改写成 `/sun/raw/…`，支撑「复制本页」这类直接取 Markdown 的操作。`internal_port` 与 `mint_port` 均为回环地址，局域网只放行 `site_port`。

## 子模块一览

| 子模块 | 对外面 | 关键组件 | 文档 |
| --- | --- | --- | --- |
| `web_publishing` | HTTP 站点、`/sun/*` 接口、`/s/*` 短链、`/mcp` 挂载点 | `prepare_publish`、`install_loader`、`apply_navigation`、`apply_branding`、`render_caddyfile`、`create_app`、`LinkStore` | [web_publishing](external_interfaces_and_integrations/web_publishing.md) |
| `ai_services` | 流式问答、搜索、建议问题、只读 MCP 工具 | `LLMClient`、`answer_stream`、`collect_hits`、`execute_tool`、`build_mcp`、`_knowledge` | [ai_services](external_interfaces_and_integrations/ai_services.md) |
| `feishu_integration` | 飞书知识空间（Wiki + Docx）增量镜像与自检 | `FeishuClient`、`to_feishu_markdown`、`sync_feishu`、`desired_nodes`、`self_check`、`StateStore` | [feishu_integration](external_interfaces_and_integrations/feishu_integration.md) |

三者的耦合点很少：`web_publishing` 只负责把 `ai_services` 的能力挂到路由上并做 SSE 封装；`feishu_integration` 与 HTTP 层没有调用关系，只与 `state.json` 和文档目录打交道。

## 共性行为与降级策略

- **配置统一注入**：端口、`LLM_*` / `EMBEDDING_*` / `RERANK_*`、`FEISHU_*` 全部来自 `sundocs.env` 或同名环境变量，经 `Settings` 校验后注入各组件，非法值在加载期即报错，运行期不会收到越界取值。
- **未配置即降级，不影响其余能力**：未配置对话模型时 `/sun/chat/api` 返回 503 并列出缺失变量，`/sun/suggest` 返回空列表，但 `/sun/search` 与 MCP 端点继续可用；未配置嵌入则检索退化为纯关键词模式，并在 `warning` 中告知前端。
- **发布门控**：`published_revision` 为空时 `ai_services` 不构造只读文件视图，问答退化为「仅检索资料」，MCP 的文件类工具返回空或 `not_found`。
- **失败纳入调度重试**：飞书任一篇失败会把本轮 `RunResult.ok` 置假，从而触发 `core_runtime_sync_engine` 中调度器的指数退避；正文替换、节点创建等步骤都是幂等的，重跑不会重复写入。
- **可离线测试**：`LLMClient` 的 `transport`、`FeishuClient` 的 `transport` / `clock`，以及 `sync_feishu` 的 `read_blob` / `save` 注入点，使全部对外交互都能用假实现驱动。

## 相关文档

- 子模块：[web_publishing](external_interfaces_and_integrations/web_publishing.md)、[ai_services](external_interfaces_and_integrations/ai_services.md)、[feishu_integration](external_interfaces_and_integrations/feishu_integration.md)
- 上游运行时：[core_runtime](core_engine_and_document_processing/core_runtime.md)、[core_runtime_sync_engine](core_engine_and_document_processing/core_runtime/core_runtime_sync_engine.md)
- 文档集合、快照与标题规则：[docs_processing](core_engine_and_document_processing/docs_processing.md)
- 配置项与校验规则：[core_runtime_configuration](core_engine_and_document_processing/core_runtime/core_runtime_configuration.md)